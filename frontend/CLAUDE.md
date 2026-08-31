# CLAUDE.md — frontend/

Next.js 16 前端——展示 + 交互 + 可视化渲染。业务计算（LP、ONNX 推理）在 FastAPI 后端；GPU 渲染（MapLibre GL JS、deck.gl）在浏览器端。本文件是 agent 开发页面、路由、组件、lib/ 与 types/ 的**唯一**上下文入口——components/* 与 lib/ 的二级 CLAUDE.md 已合并入本文件，不再单独维护。

## 依赖规则

```
frontend/ 只依赖:
  - api/             (HTTP only——通过 lib/api.ts 统一调用 API 端点)
  - types/scenario.ts (TypeScript 接口定义)
  - types/city.ts     (city map 类型定义)
  - lib/city-data.ts  (静态数据访问——composer 产出)
  - React 19 / Next.js 16 / Recharts / Cytoscape.js / deck.gl / MapLibre GL JS / ONNX Runtime Web
  - Tailwind CSS / CSS Modules

frontend/ 禁止:
  - 直接 import thermanexus/   (Python 核心库不可被前端引用)
  - 直接 fetch() 访问 API 端点  (走 lib/api.ts)；静态数据访问走 lib/city-data.ts
  - 组件间直接通信            (NetworkEditor ↔ FlowAnimation 通过 page state 通信)
  - any 类型无注释            (strict mode + noUncheckedIndexedAccess)
```

## 外部依赖清单

frontend/ 从外部 import 的确切符号：

| 导入符号 | 来源 | 用途 |
|---------|------|------|
| `OptimizeResult, ParetoPoint, MPCLog, ScenarioMeta` | `@/types/scenario` | 核心数据类型——所有页面和图表组件 |
| `runOptimize(scenarioId, pareto)` | `@/lib/api` | POST /optimize——optimize page |
| `runPareto(scenarioId, nPoints)` | `@/lib/api` | POST /pareto——dashboard page（DIRECT_API 直连） |
| `runMPC(scenarioId, nSteps, mode)` | `@/lib/api` | POST /mpc/run——mpc page |
| `listScenarios()` | `@/lib/api` | GET /scenario——scenario page |
| `getScenario(id)` | `@/lib/api` | GET /scenario/{id}——scenario page |
| `createScenario(data)` | `@/lib/api` | POST /scenario——scenario page |
| `updateScenario(id, data)` | `@/lib/api` | PUT /scenario/{id}——scenario page |
| `deleteScenario(id)` | `@/lib/api` | DELETE /scenario/{id}——scenario page |
| `loadONNXModel(path)` | `@/lib/onnx` | ONNX Runtime Web 推理——mpc page（浏览器端 NN 回放） |
| `runLLMChat(messages, model)` | `@/lib/api` | POST /llm/chat——LLMChat 组件 |
| `React, useState, useEffect` | `react` | React hooks——所有页面和组件 |
| `Recharts (BarChart, AreaChart, ...)` | `recharts` | 声明式图表——charts/ 各组件 |
| `cytoscape` | `cytoscape` | 管网图编辑——NetworkEditor.tsx |
| `fetchCityMeta, fetchCitySummaries, getPmtilesUrl` | `@/lib/city-data` | 静态城市数据——city/ 组件 |
| `@deck.gl/core, @deck.gl/layers, @deck.gl/geo-layers, @deck.gl/aggregation-layers, @deck.gl/mapbox` | `@deck.gl/*` | **仅 /deck-showcase 展示页**（app/deck-showcase/，独立场景）。⚠️ deck.gl 9 shader 在本项目所有浏览器渲染静默失败——业务代码（city/ + canvas/）一律不用 |
| `maplibregl` | `maplibre-gl` | 地图引擎——MapCanvas.tsx (BSD, 无 API Key, 无外网瓦片)，全部业务地图 maplibre 原生渲染 |
| `pmtiles` | `pmtiles` | PMTiles 矢量瓦片协议——maplibre 原生 Protocol（MapCanvas）+ deck-showcase 桥 |
| `Tailwind CSS` | `tailwindcss` | 原子化样式——全局 |

## 公开接口

frontend/ 页面路由（Next.js App Router file-based routing）：

| 路由 | 页面组件 | 主要 props 来源 | 状态 |
|------|---------|---------------|------|
| `/` | `app/page.tsx` | 无（静态导航 hub） | ✅ 骨架 |
| `/data` | `app/data/page.tsx` | CitySelector + Tab[场景列表\|城市地图]（原 /scenario + /city 合并） | ✅ 新建 |
| `/scenario` | `app/scenario/page.tsx` | 场景编辑器（支持 ?new=true / ?id=xxx，从数据中枢进入） | ✅ 保留 |
| `/optimize` | `app/optimize/page.tsx` | lib/api.ts → runOptimize() | ✅ 骨架 |
| `/dashboard` | `app/dashboard/page.tsx` | lib/api.ts → runOptimize() | ✅ 骨架 |
| `/mpc` | `app/mpc/page.tsx` | lib/api.ts → runMPC() | ✅ 骨架 |
| `/city` | `app/city/page.tsx` | 重定向到 /data（城市选择已合入数据中枢） | ✅ 兼容 |
| `/city/[city]` | `app/city/[city]/page.tsx` | 保留兼容（数据中枢内嵌同组件 CityMapTab） | ✅ 保留 |
| `/deck-showcase` | `app/deck-showcase/page.tsx` | deck.gl 高级视觉展示（独立，仅 Chrome） | ✅ |

组件树中的数据流方向（单向——Page → props → 子组件）详见 §组件树与数据流。

Types 与后端手动同步：
- `frontend/types/scenario.ts` ↔ `contracts/scenario.py` + `orchestration/api/schemas.py`
- `frontend/types/city.ts` ↔ `contracts/physical.py` + composer 的 gpkg/meta.json schema
- `snake_case` (Python) ↔ `camelCase` (TypeScript)
- `Optional[X]` ↔ `X | null`
- `Literal["a","b"]` ↔ `"a" | "b"`

## 目录结构与职责

```
frontend/
├── app/                    # App Router 页面（Next.js file-based routing）
│   ├── layout.tsx          # 根 layout + metadata
│   ├── page.tsx            # 首页（导航 hub）
│   ├── scenario/           # 场景管理（预设选择 + JSON/YAML 上传 + 表单编辑）
│   ├── optimize/           # 优化运行（一键触发 + 进度 + forge/ 预览）
│   ├── dashboard/          # 结果仪表盘（图表 + GISMapView 可选）
│   ├── mpc/                # MPC 演示（3 面板 + 回放 + 实时指标）
│   └── city/               # 保留兼容路由（重定向到 /data）
├── components/             # 职责详见 §组件模块职责
│   ├── charts/             # 13 图表组件（Recharts 纯展示）
│   ├── network/            # 管网编辑（Cytoscape.js）+ 流动画（WebGPU/Canvas）+ GISMapView
│   ├── mpc/                # MPC 仪表盘 + 滑块 + 连接面板 + ThermasimView
│   ├── llm/                # LLM 对话 + ToolCallCard
│   ├── canvas/             # MapCanvas（全页持久化底图 + 建筑多边形/质心 + 图层切换）
│   ├── canvas/             # MapCanvas.tsx（maplibre 底图画布）+ LoadingSkeleton
│   ├── nav/                # TabNav + TopBar + ThemeToggle + LLMDrawer + ErrorBanner
│   ├── panels/             # 工作流面板（Prepare/Solve/Plan/Topology/Validate/Compare/Sensitivity）
│   ├── compose/            # 城市构成页组件（KpiCards, ZoneMatrix, ZoneChoropleth, TypicalYearChart）
│   └── demo/               # DemoDataLoader
├── lib/                    # 工具库（详见 §lib/ 与 types/ 约定）
│   ├── api.ts              # HTTP client——API 通信唯一出口
│   ├── city-data.ts        # 静态数据访问——composer 产出（fetchCityMeta, getPmtilesUrl）
│   ├── maplibre.ts         # registerPmtilesProtocol + matchExpr 共享工具
│   ├── llm.ts              # LLM function calling loop
│   ├── scenario-tools.ts   # 12 tool definitions (JSON Schema + Zod)
│   ├── onnx.ts             # ONNX Runtime Web 封装
│   ├── css-var.ts          # 运行时读取 CSS 自定义属性（theme token → 具体色值）
│   ├── demo-data.ts        # 演示用 mock 数据
│   ├── anomaly-transform.ts# 诊断 anomalyType → store Anomaly.type 映射
│   └── version.ts          # APP_VERSION（与 package.json 同步）
└── types/                  # TS 接口——前后端契约
    ├── scenario.ts         # 与 contracts/scenario.py + orchestration/api/schemas.py 手动同步
    └── city.ts             # 与 contracts/physical.py + composer gpkg/meta.json 手动同步
```

## 组件树与数据流

```
Page (owns all state, calls lib/api.ts)
  ├── NetworkEditor       ← props: zones, pipes, onPipesChange, violationHighlight?
  ├── GISMapView          ← props: zones, pipes, coordinates (Sprint 4, 可选替代 NetworkEditor)
  ├── FlowAnimation       ← props: flows (per pipe, per timestep), pipes
  ├── MapCanvas          ← 全页持久化底图（landuse/roads/异常点 + 建筑多边形/质心 + 图层切换）(props: 无，自订阅 store)
  ├── CapacityChart       ← props: capacities, zoneIds, sourceIds
  ├── DispatchChart       ← props: dispatch, zoneIds, sourceIds, timestepLabels
  ├── CostChart           ← props: costBreakdown {capex, fuel, electricity, carbon, total}
  ├── EmissionChart       ← props: scenarios[] {name, totalEmissionTco2, emissionIntensity}
  ├── StorageChart        ← props: storageSoc, storageIds, zoneIds, timestepLabels
  ├── ParetoChart         ← props: points[] {cost, emission, renewableShare, lcoh}, onPointClick?
  ├── SankeyChart         ← props: flows[] {source, target, value}
  ├── LoadDurationChart   ← props: demand[][], zoneIds
  ├── HeatmapChart        ← props: demand[][], zoneIds, timestepLabels
  ├── MPCDashboard        ← props: MPCLog（timesteps, currentStep, zoneIds, sourceIds, storageIds）
  │     └── MPCSlider     ← props: playing, speed, step + setters
  └── LLMChat             ← props: scenarioId
```

**数据流规则**：
1. Page 调用 `lib/api.ts` 获取数据 → 存入 page-level state
2. Page 将数据作为 props 传给子组件
3. 组件通过 lib/ 函数获取数据——不直接调 fetch()；副作用限于 useEffect
4. NetworkEditor 和 FlowAnimation 只通过 page state 通信（如 `pipes` 被两者共享）
5. 图表组件共享 `OptimizeResult` 接口，不共享 base class

## 组件模块职责

### charts/ —— 图表组件（Recharts 纯展示，16 个）

纯展示层：props 进 → JSX 出，无副作用。**禁止**调 lib/api.ts / onnx.ts（数据由 page 以 props 传入）、import 兄弟组件、修改 props。

| 组件 | Props | 图表类型 | 状态 |
|------|-------|---------|------|
| `CapacityChart` | `{ data: OptimizeResult }` | `BarChart` per zone × technology | ✅ 已实现 |
| `DispatchChart` | `{ data: OptimizeResult }` | 堆叠面积图 `AreaChart`（24h 典型日） | ✅ 已实现 |
| `CostChart` | `{ data: OptimizeResult }` | `PieChart`（CAPEX/燃料/电/碳） | ✅ 已实现 |
| `EmissionChart` | `{ data: OptimizeResult[] }` | `BarChart` 多场景排放对比 | ✅ 已实现 |
| `StorageChart` | `{ data: OptimizeResult }` | `LineChart` SOC 时序（3624h） | ✅ 已实现 |
| `ParetoChart` | `{ data: ParetoPoint[], kneePoint?, topsisPoint? }` | 交互式散点 `Scatter`（点选看详情 + 膝点/TOPSIS 高亮） | ✅ 已实现 |
| `SankeyChart` | `{ data: OptimizeResult }` | 能流桑基图（自定义 SVG——Recharts 不支持桑基图） | ✅ 已实现 |
| `LoadDurationChart` | `{ data: OptimizeResult }` | `LineChart` 负荷持续曲线（8760h 降序） | ✅ 已实现 |
| `HeatmapChart` | `{ data: OptimizeResult }` | 源荷匹配热力图（zone × timeslot，CSS grid/SVG rects） | ✅ 已实现 |
| `ComparisonChart` | `{ hourly: {time, lpDispatch, simDispatch}[], sourceId }` | 双线对比（LP 调度 vs 仿真） | ✅ 已实现 |
| `BenchmarkRadarChart` | `{ dims: BenchmarkDim[], series: BenchmarkSeries[] }` | 五维方案对比雷达图（slide 7） | ✅ 已实现 |
| `TechMixChart` | `{ capacities: Record<sourceId, Record<zoneId, MW>> }` | 技术构成饼图（Pareto 点） | ✅ 已实现 |
| `PipeSizingTable` | `{ rows: PipeSizingRow[] }` | 管径选型表 | ✅ 已实现 |
| `TornadoChart` | `{ data: TornadoDataItem[], height?, lowLabel?, highLabel?, unit? }` | Tornado 图（参数影响排序——水平条形） | ✅ 已实现 |
| `CarbonReductionChart` | `{ data: CarbonReductionDataItem[], height? }` | 碳减排对比图（基准 vs 优化分组条形） | ✅ 已实现 |
| `SourceLoadMatchingChart` | `{ data: SourceLoadMatchingDataItem[], height? }` | 源荷匹配综合图（KPI 摘要 + 热力图 + 过欠热柱状） | ✅ 已实现 |

**关键约定**：
1. 数据转换在组件内：接收 `OptimizeResult` 子集 → 内部 extract → Recharts `data` prop（不建额外 transformation 模块）
2. 纯函数：无 useEffect 调 API，无 useState（局部 hover/tooltip state 除外）
3. 每个图表一个文件，通过 `index.ts` barrel export——共享的是 `OptimizeResult` 接口，不共享 base class / 不继承
4. 颜色方案：viridis 色阶（与 matplotlib 图表一致），用 Recharts `fill` prop，不用全局 CSS：

```typescript
const SOURCE_COLORS: Record<string, string> = {
  coalCHP:      "#440154",  // 深紫
  gasBoiler:    "#3b528b",  // 蓝
  airHP:        "#21918c",  // 青
  waterHP:      "#5ec962",  // 绿
  solarThermal: "#fde725",  // 黄
  wasteHeat:    "#35b779",  // 绿蓝
  biomass:      "#31688e",  // 深蓝
  electricBoiler: "#440154", // 紫
};
```

5. 响应式：`<ResponsiveContainer width="100%" height={300}>`——不硬编码像素
6. 每个图表自定义 tooltip——显示单位（kW, 万元, tCO₂）
7. BarChart / PieChart 数据按值降序排列

### network/ —— 管网编辑 + 流动画 + GIS

NetworkEditor（Cytoscape.js 编辑）、FlowAnimation（WebGPU/Canvas 粒子流）、GISMapView（maplibre GIS 底图）。NetworkEditor 与 FlowAnimation 通过 page state 通信，**绝不互相 import**。

| 组件 | Props | 职责 | 状态 |
|------|-------|------|------|
| `NetworkEditor` | `{ zones, pipes, onPipesChange }` | Cytoscape.js 拖拽编辑 + 导出 JSON | ✅ |
| `FlowAnimation` | `{ pipes, flows, currentStep, playing }` | WebGPU/Canvas 粒子流动画 | ✅ |
| `GISMapView` | `{ zones, pipes, coordinates }` | maplibre GIS 底图（可选替代 NetworkEditor） | ✅ |
| `HydraulicConvergence` | `{ frames: HydraulicStreamFrame[], running }` | 水力流式收敛可视化 | ✅ |

**NetworkEditor 交互行为**：

| 操作 | 触发方式 | 效果 |
|------|---------|------|
| 拖拽节点 | mouse drag | 移动节点位置（纯视觉，不改变拓扑） |
| 选择管段 | click | 高亮（蓝色边框） |
| 编辑管段 | double-click | 弹出编辑面板：长度、直径 |
| 新建管段 | 右键 → "添加管段" | 选起点终点 → 创建默认 PipeDef |
| 删除管段 | 右键 → "删除管段" | 确认 → 移除 edge |
| 导出 | 工具栏按钮 | 收集所有边 → onPipesChange |

**关键约定**：
1. Cytoscape 实例存 `useRef<Core>`——不触发 re-render；`onPipesChange` 只在用户明确导出时调用（拖拽不触发）
2. 节点 ID = zone.id（字符串），边 ID = `"${fromZone}-${toZone}"`；props.pipes 从外部变化（如 LLM 改场景）时重新同步 `cy.json()`
3. FlowAnimation 首选 **WebGPU**（`navigator.gpu`，粒子 >1000 时并行），Safari/旧浏览器 fallback **Canvas 2D**（requestAnimationFrame）；粒子数 ≤5000 保 60fps
4. 粒子速度 ∝ flow / 截面积；供热=红、回水=蓝；`currentStep` 变化只更新速度/密度不重建粒子；卸载时 `cancelAnimationFrame` / 释放 GPU buffer
5. 两组件由 Page 协调：`state: pipes, flows, zonePositions, currentStep`；`NetworkEditor ←onPipesChange→ setPipes`
6. Cytoscape.js 在 jsdom 中不可用——NetworkEditor 测试须 mock `cytoscape` 模块

### mpc/ —— MPC 演示（3 面板 + 回放）

| 组件 | Props | 职责 | 状态 |
|------|-------|------|------|
| `MPCDashboard` | `{ mpcLog: MPCLog }` | 3 面板主控 + 指标摘要（状态 owner） | ✅ |
| `MPCSlider` | `{ playing, setPlaying, speed, setSpeed, step, setStep, maxStep }` | 播放控制（纯 UI） | ✅ |
| `MPCConnectionPanel` | `{ connected, onToggle, mpcDetails }` | MPC↔thermasim 闭环连接开关 + 指标 | ✅ |
| `ThermasimView` | `{ outdoorTemp, isDaytime, timestamp, simMode, currentStep }` | 仿真场景可视化视图 | ✅ |

**3 面板结构**（各面板从 `mpcLog.timesteps[step]` 取数据）：
- 面板 1 **DispatchWindow**：48h 前瞻堆叠 AreaChart（各 source 异色），X=未来 48h，Y=调度功率 [kW]，灰色竖线标注当前时刻 t=step
- 面板 2 **IndoorTemp**：LineChart 实际 T_in vs 上下界（上 22°C 红虚线 / 下 18°C 蓝虚线），超界标记红色背景警告
- 面板 3 **StorageSOC**：各储热设备 SOC AreaChart，X=过去 72h + 未来 24h，Y ∈ [0,1]
- 实时指标：累计成本 [万元] | 累计排放 [tCO₂] | 可再生占比 [%] | 约束违反次数

**播放逻辑**：`playing=true → setInterval(1000/speed ms) → step++`；`step >= maxStep → setPlaying(false)`；滑块拖动 `setStep(n)`。

**关键约定**：
1. 状态管理在 MPCDashboard 内部——page 只传 `mpcLog`
2. MPCSlider 是纯 UI 组件——只接收 props + setters，不管理播放逻辑、不直接操作 setInterval；`maxStep` 从外部传入不硬编码
3. 三个面板独立——面板数据转换在本组件内完成，不创建额外 transformation 模块

### llm/ —— LLM 对话 + ToolCallCard

| 组件 | Props | 职责 | 状态 |
|------|-------|------|------|
| `LLMChat` | `{ scenarioId, currentScenario, onScenarioChange, onOptimizeResult }` | 对话界面：消息列表 + tool call 卡片 + rewind | ✅ |
| `ToolCallCard` | `{ toolName, args, result?, isExecuting? }` | tool call 执行卡片（应用/撤销） | ✅ |
| `LLMSettings` | `{ model, setModel, models }` | 模型选择器 | 待创建 |
| `LLMDiff` | `{ before, after, onAccept, onReject }` | 场景修改前后 diff 对比 | 待创建 |

**LLMChat 发送流程**（走 `lib/api.ts` 的 `POST /llm/chat`——前端不知道 LLM provider、不持有 credentials）：
1. 用户输入 → push user message
2. POST /llm/chat (messages + tools)
3. 若 LLM 返回 text → push assistant message
4. 若 LLM 返回 tool_calls → 执行 tool executors → push tool result → 再次 POST /llm/chat (with tool result) → 重复 3/4
5. 最大轮次 10（防无限循环）
6. **Rewind**：点任意 assistant message → "从此重新开始" → 后续消息丢弃，保留 tool call 历史以便 undo

**Tool Call 卡片**：显示 tool 名称 + 参数 + 执行结果（成功/失败 + message）；"应用修改"按钮 → 调 `onScenarioChange(modifiedScenario)`；"撤销"按钮 → revert。**Tool executor 执行 ≠ 应用修改**——用户点"应用修改"才回调。

**LLMDiff 显示维度**：

| 区段 | 比较内容 |
|------|---------|
| technologies | 新增/移除 source 或 storage |
| capacities | 容量增减 |
| network | 新增/移除/修改管段 |
| economic | 价格/折现率变化 |
| comfort | T_min / T_max 变化 |

（LLMSettings 模型列表从后端 `GET /llm/models` 获取，待添加端点；不存储 API key；模型切换保留消息历史。）

### canvas/ —— 全页持久化底图（maplibre 原生）

> ⚠️ 曾用 deck.gl 渲染（DeckGLMap）——deck.gl 9 shader 在本项目所有浏览器静默渲染失败，已全部改 maplibre 原生（fill/line/circle/fill-extrusion）。deck.gl 仅保留在 /deck-showcase（独立展示页）。业务地图一律 maplibre 原生。

`MapCanvas` 挂载在根布局（`app/layout.tsx`），全页持久化，自订阅 `useAppStore`（cityId / anomalies / highlightDevice）。渲染：landuse + roads + 异常点（store 驱动）+ 建筑多边形（2D/3D/outline）+ 建筑质心圆点。左上浮动图层切换（多边形/质心/两者/关闭 + 2D/3D）。禁止导入 `@deck.gl/*`。

| 组件 | 职责 | 行数 | 状态 |
|------|------|------|------|
| `MapCanvas.tsx` | 全页持久化底图——maplibre 原生（landuse/roads/异常点/建筑多边形/质心）+ 左上图层切换 UI + store 订阅 | ~430 | ✅ |

**MVT 属性对照表**（实测 西安.pmtiles，snake_case）：

| source-layer | 属性 | 说明 |
|---|---|---|
| buildings | `building_id`（唯一→feature-state 用）、`building_type_idx`（0=res/1=com/2=ind/3=pub）、`zone_id`、`height_m`、`height_var`、`source`(gba/osm_transfer)、`gba_id`、`era_idx`（0=1980前 1=1980–2000 2=2001–2015 3=2015后）、`n_floors`、`U_wall_W_per_m2K`、`floor_area_m2`、`is_heated`；2026-08-10 spec 追加：`U_roof_W_per_m2K`、`SHGC`、`ACH`、`terminal_type`、`design_supply_return_C`、`radiator_exp_b`、`tn_C`、`thermal_mass_kJ_per_m2K`、`internal_gains_W_per_m2`、`schedule_type`、`existing_or_planned`、`has_dhw`、`persons` 等（gpkg_writer `_BUILDING_COLUMNS_FRONTEND` 39 列全量进瓦片——tile.py 无属性过滤） | 富属性自 2026-08-02 起由 composer 白名单写出 + `scripts/backfill-city-building-attrs.py` 回填全部已 compose 城市；西安/济南的 U_wall 为 GB 50736 **基础值**（原 ±10% rng 噪声不可恢复）。era 过滤/供暖开关/连续着色均有效。**新列需 tile 重生成后可见**（当前主仓库瓦片为旧版，PropertyTable 条件渲染安全跳过） |
| roads | `highway_type`、`length_m`、`osm_id`、`road_id` | 颜色 match highway_type |
| landuse | `landuse_type`、`area_m2`、`osm_id`、`landuse_id` | 值域含 brownfield 等未收录项——fallback 必须保留 |
| existing_primary_pipes | `from_zone`/`to_zone`/`length_m`/`diameter_mm`/`capacity_mw` | legacy 一级管网 |
| existing_sources | `zone_id`/`technology`/`capacity_mw` | 既有热源点 |
| substations | `zone_id`/`capacity_mw` | 换热站点 |
| existing_secondary_pipes | — | 保持不渲染 |

**数据流**：`MapCanvas` 自订阅 `useAppStore`（cityId 切城市 / anomalies 异常点 / highlightDevice 高亮）；建筑多边形/质心 + 2D|3D 视图由本地 `useState` + 左上浮动 UI 控制（`setLayoutProperty` 切换 visibility）。PMTiles 通过 maplibre 原生 Protocol（`pmtiles://` source + `registerPmtilesProtocol`）加载；建筑属性（`MvtBuildingProps`，snake_case）存 MVT feature.properties；3D 挤出高度 = `height_m`（真实高度，非 nFloors×3），颜色按 building_type_idx 匹配。

**类型定义**（全部来自 `types/city.ts`，与 composer 的 meta.json / gpkg schema 手动同步）：`CityMeta`（城市元数据）、`CitySummary`（城市列表摘要）、`MvtBuildingProps`（单栋建筑 MVT 属性）、`CityHoverInfo`（hover/click 判别联合）、`BuildingType`（`"residential" | "commercial" | "industrial" | "public"`）、`ColorByMode`（`"buildingType" | "era" | "nFloors" | "uWall" | "floorArea"`）、`FilterState`（筛选状态，仍被 compose 页 / CityMapTab 旧引用保留）。

## lib/ 与 types/ 约定

### types/ —— 前后端契约（手动同步）

- `types/scenario.ts`：12 接口——`ScenarioMeta, BuildingCluster, Zone, PipeDef, TechnologyOverride, Scenario`（场景定义）+ `OptimizeResult, ParetoPoint, MPCLog`（优化结果）+ `BuildingStats`（zone 聚合热指标，优化层预备；camelCase 与 contracts BuildingStats to_camel 对齐）
- `types/city.ts`：city map 类型（CityMeta, CitySummary, MvtBuildingProps, ...）
- 修改流程：先改 `contracts/scenario.py` → 同步改 `types/scenario.ts` → 同步改 `orchestration/api/schemas.py`（city.ts 对应 `contracts/physical.py` + composer gpkg/meta.json）
- 同步规则：Pydantic `snake_case` → TS `camelCase`；`Optional[X]` → `X | null`（非 `undefined`——JSON 序列化不保留 undefined）；`Literal["a","b"]` → `"a" | "b"`

### lib/api.ts —— API 客户端（唯一入口）

```typescript
const BASE = "/api";                          // next.config.ts rewrite → :8002
const DIRECT_API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8002";
// 重端点绕过 Next dev 代理直连后端——代理有硬 30s 超时（pareto / validate ~40s /
// compare 分钟级 / diagnostics ~20s / hydraulic/stream 均超）。CORS 已允许 :3000。
```

端点（全部经 `fetchJSON` 封装，错误抛 `ApiError(status, message, code)`）：
- 场景 CRUD：`listScenarios / getScenario / getScenarioYaml / createScenario / updateScenario / deleteScenario`
- 优化：`runOptimize(scenarioId, pareto=false)`（/optimize）；`runPareto(scenarioId, nPoints=15)`（DIRECT_API /pareto——**snake_case 端到端**，wire 形式在客户端映射为 camelCase ParetoPoint）
- MPC `runMPC(scenarioId, nSteps=168, mode="lp"|"nn")`（/mpc/run）；LLM `runLLMChat(messages, model)`（/llm/chat）
- 仿真：`generateScenario / initSimulation / stepSimulation / getSimHealth`
- **DIRECT_API 直连**（绕 Next dev 代理 30s 硬超时）：`runPareto / streamHydraulic / runValidation / runCompare / runSensitivity / runDiagnostics`

**约定**：
1. 所有函数返回 Promise——调用方处理 loading/error/data 三态
2. 不在此层做数据转换——返回后端 JSON 的 `data` 字段（runPareto 的 snake_case→camelCase 映射是唯一例外）
3. 新增端点 = 新增函数，不修改已有签名
4. 组件/页面绝不直接调 fetch() 访问 API 端点

### lib/city-data.ts —— 静态城市数据

- `fetchCityMeta(city)` → `/data/city/{city}/{city}_meta.json`；`fetchCitySummaries()` → `/data/cities.json`；`getPmtilesUrl(city)` → pmtiles public URL；`cityMatchesQuery(cityName, query)` → 中文子串 + 拼音首字母匹配
- 不走 API，直接 fetch Next.js 静态文件；`DATA_BASE = "/data/city"`（对应 `public/data` symlink）
- 404 语义：`fetchCitySummaries` 返回空数组，`fetchCityMeta` 抛 Error
- pmtiles 瓦片读取走 maplibre 原生 Protocol（MapCanvas 的 `pmtiles://` source）或 /deck-showcase 自带桥——lib 不持有 pmtiles 桥

### lib/maplibre.ts —— maplibre 共享工具

`registerPmtilesProtocol`（幂等注册）+ `matchExpr`（match 表达式构造，数字 key 自动转数字字面量）。

### lib/onnx.ts —— 浏览器端推理

- `loadForecastModel`：输入 [1, 72, 8]（72h past × 8 features）→ 输出 [48] heat_demand forecast
- `loadPolicyModel`：输入 [1, state_dim ~80] → 输出 [30] action vector
- Execution provider 顺序 `["webgpu", "wasm"]`——优先 GPU，fallback CPU；模型路径由调用方提供（不硬编码）；推理不修改 session（纯函数）

### lib/llm.ts + lib/scenario-tools.ts —— LLM 工具

- `lib/llm.ts`：`chat(messages, model)` / `chatWithTools(messages, tools, model)`——调 POST /llm/chat（后端代理到外部 LLM API，credentials 在后端，不暴露到浏览器）
- `lib/scenario-tools.ts`：12 tool definitions——`addSource, removeSource, modifyCapacity, modifyStorage, modifyPipe, modifyEconomicParam, modifyComfort, runOptimize, compareResults, explainResult, diagnoseInfeasibility, suggestImprovement`；每 tool 为 `{ name, description, parameters (JSON Schema), executor (Zod-validated pure function) }`

## 实现顺序

```
types/scenario.ts          ← 第 0 批：已完成（12 接口），所有组件依赖此文件
lib/api.ts                 ← 第 0 批：已完成，是所有数据获取的唯一入口
    ↓
pages/                     ← 第 1 批：layout → 首页 → scenario → optimize
    ↓
components/charts/         ← 第 2 批：可与 pages 并行，每个图表是独立文件
components/network/        ← 第 2 批：可与 charts 并行
components/mpc/            ← 第 3 批：依赖 lib/api.ts（MPCLog 类型）
components/llm/            ← 第 3 批：依赖 lib/api.ts（POST /llm/chat）
```

## 实现规范

### 页面模板

```typescript
"use client";

import { useState, useEffect } from "react";
import { runOptimize, type OptimizeResult } from "@/lib/api";

export default function OptimizePage() {
  const [result, setResult] = useState<OptimizeResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleOptimize = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await runOptimize("default");
      setResult(data);
    } catch (e) {
      setError(e instanceof Error ? e.message : "未知错误");
    } finally {
      setLoading(false);
    }
  };

  return (
    <main>
      <button onClick={handleOptimize} disabled={loading}>
        {loading ? "求解中..." : "开始优化"}
      </button>
      {error && <div className="error">{error}</div>}
      {result && <DashboardResult result={result} />}
    </main>
  );
}
```

### 组件模板

```typescript
"use client";

import type { OptimizeResult } from "@/types/scenario";

interface Props {
  data: OptimizeResult;
}

export function CapacityChart({ data }: Props) {
  // props in → JSX out。数据通过 lib/ 函数获取，不持有 page state。
  return <div>...</div>;
}
```

### 关键约定

1. **`"use client"`**：所有交互组件必须声明（Next.js App Router 默认 server component）
2. **只从 `@/lib/api` 和 `@/types/scenario` import**——组件不直接依赖后端实现
3. **`any` 禁用**：`tsconfig.json` 已开 `strict` + `noUncheckedIndexedAccess`
4. **图表组件**：props 定义为 `{ data: OptimizeResult }` 或子集（如 `{ capacities: Record<string, Record<number, number>> }`），不接收整个 page state
5. **错误边界**：每个 page 处理 loading / error / empty 三态
6. **NetworkEditor ↔ FlowAnimation**：通过 page state 的 `pipes` 和 `flows` 通信，绝不直接 import 对方

## 技术栈约定

| 技术 | 用途 | 约束 |
|------|------|------|
| Recharts | 声明式图表 | `<BarChart>`, `<AreaChart>`, `<LineChart>`, `<PieChart>`, `<Scatter>` |
| Cytoscape.js | 管网图编辑 | 仅在 NetworkEditor 中使用 |
| WebGPU / Canvas | 流动画 | 仅在 FlowAnimation 中使用 |
| MapLibre GL JS | GIS 底图（可选） | 仅在 dashboard page 中使用，无 API key |
| ONNX Runtime Web | 浏览器端 NN 推理 | 仅在 lib/onnx.ts 中使用，fallback 到 wasm |
| Tailwind CSS | 样式 | 不使用全局 CSS（除 layout.tsx 的 reset） |

## Contract Test 规范

| 测试对象 | 测试文件 | 关键断言 |
|---------|---------|---------|
| lib/api.ts | `tests/api.test.ts` | MSW mock 后端，各端点参数正确、错误处理 |
| types | — | `tsc --noEmit` 零错误 |
| 各页面 | `tests/pages/*.test.tsx` | 三态渲染（loading/error/data） |
| 各图表 | `tests/charts/*.test.tsx` | 给定 mock OptimizeResult → render 不 crash |
| NetworkEditor | `tests/network/NetworkEditor.test.tsx` | mock `cytoscape` 模块（jsdom 不可用）→ render 容器 |
| FlowAnimation | `tests/network/FlowAnimation.test.tsx` | mock pipes+flows → render canvas |
| MPCDashboard | `tests/mpc/MPCDashboard.test.tsx` | 给定 mock MPCLog → 3 面板渲染 |
| MPCSlider | `tests/mpc/MPCSlider.test.tsx` | 点击 ▶ → setPlaying(true) 被调 |
| LLMChat | `tests/llm/LLMChat.test.tsx` | MSW mock /llm/chat → tool call 卡片渲染 → 应用修改 |
| LLMSettings / LLMDiff | `tests/llm/*.test.tsx` | 切模型 → setModel 被调 / before→after diff 正确 |
| onnx.ts | `tests/onnx.test.ts` | 加载 mock ONNX → inferForecast 返回 [48] |
| llm.ts | `tests/llm.test.ts` | tool call 循环正确解析 |

Mock 模式：图表用全字段 `mockResult: OptimizeResult`；MPC 用 `mockMPCLog`（timesteps[] + metrics{totalCost, totalEmission, violationCount, regretPct}）；LLM 用 MSW mock `POST /llm/chat`（reply + tool_calls）。

## 环境变量

| 变量 | 用途 | 默认值 |
|------|------|--------|
| `NEXT_PUBLIC_API_URL` | FastAPI 后端地址（orchestration 唯一后端，DIRECT_API 直连用） | `http://localhost:8002` |

## 常见问题

### "Failed to fetch" 错误

`lib/api.ts` 的 `BASE` 设为 `"/api"`（相对路径），配合 `next.config.ts` rewrite 代理：

```ts
async rewrites() {
  return [{ source: "/api/:path*", destination: `${API_URL}/:path*` }];
}
```

若 `BASE` 仍为绝对地址（或直连地址端口非 8002），浏览器端 `localhost` 指向客户端本机而非服务器 → `Failed to fetch`。重端点（pareto/validate/compare/diagnostics）必须走 `DIRECT_API` 直连——Next dev 代理有硬 30s 超时。

### 后端返回 snake_case 字段

API schemas 需配置 `model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)`。若后端更新后前端仍读到 `solver_time_s` 而非 `solverTimeS`，检查 schema 是否包含此配置。（例外：`/pareto` 端到端 snake_case——lib/api.ts 中已映射。）

## 上下文引用

- 实现计划 → [docs/archived/plans/2026-06-19-frontend-plan.md](../docs/archived/plans/2026-06-19-frontend-plan.md)
- 后端 API 契约 → [orchestration/CLAUDE.md](../orchestration/CLAUDE.md)
- 全局约定 → [CLAUDE.md](../CLAUDE.md)（Layer 0）
- 管网推导 → [C1](../docs/derivations/physics/C1-pipe-heat-loss.md)、[C2](../docs/derivations/physics/C2-pipe-pressure-loss.md)、[C3](../docs/derivations/physics/C3-network-hydraulics.md)
- MPC 推导 → [algorithm/09](../docs/derivations/algorithm/09-mpc-recursive-feasibility.md)
- Recharts 文档 → [recharts.org](https://recharts.org) · Cytoscape.js → [js.cytoscape.org](https://js.cytoscape.org)
