# 前端 Tier 1 + Tier 2 实现规格

日期: 2026-06-20 | 状态: 设计完成

## 概述

将前端从当前骨架状态推进至两个完成层级：

- **Tier 1** — 核心工作流闭环 + 基础设施：场景→优化→仪表盘→MPC 四页功能完善、双后端 API、thermasim 独立仿真、LLM 侧边抽屉界面、调试页面 `/dev`、三态完备
- **Tier 2** — 增强可视化与交互：GISMapView、水力收敛动画、HI/密度热力图、LLM 完整读写闭环、thermasim ↔ thermanexus MPC 双服务交互、自动分区 UI、拖拽编辑

Tier 划分原则：**A（核心闭环优先）+ C（基础设施先行）**。被其他项依赖的设施和数据绑定归 Tier 1，纯展示层增强和动画归 Tier 2。

---

## 1. Infrastructure（`lib/` + `types/` + `next.config.ts`）

### 1.1 `lib/api.ts` — 双后端支持

**当前**：`BASE = "/api"` → thermanexus (端口 8000)，6 个端点。

**Tier 1 新增**：

```typescript
const BASE_THERMANEXUS = "/api";
const BASE_THERMASIM  = "/api/sim";

// 现有 6 个 thermanexus 端点不变

// 新增 thermasim 端点
generateScenario(params: GenerationParams)   → POST /api/sim/scenario/generate
initSimulation(weather, dtMin, seed?)        → POST /api/sim/simulate/init
stepSimulation(cmd: ControlCommand)          → POST /api/sim/simulate/step
getSimHealth()                               → GET  /api/sim/health
```

**`next.config.ts`** 新增 rewrite：

```typescript
{ source: "/api/sim/:path*", destination: "http://localhost:8001/:path*" }
```

### 1.2 `types/scenario.ts` — 类型扩展

**Tier 1 新增类型**（~80 行）：

```typescript
// ── thermasim 场景生成 ──
interface GenerationParams {
  city: { name: string; lat: number; lng: number };
  zones: { name: string; buildingMix: Record<string, number>; populationDensity: number }[];
  temporal: { heatingSeasonStart: string; heatingSeasonEnd: string; timeResolutionH: number };
  energy: { carbonPrice: number; electricityPrice: number; fuelPrices: Record<string, number> };
  techMix: { sourceTypes: string[]; storageTypes: string[] };
  networkPipeDensity: number;
  randomSeed?: number;
}

interface GeneratedScenario {
  scenario: Scenario;
  weather: WeatherProfile;
  demand: DemandProfile;
  electricity: ElectricityPriceCurve;
}

interface WeatherProfile {
  timesteps: string[];
  tOutdoor: number[];
  iSolar: number[];
  humidity: number[];
  windSpeed: number[];
}

interface DemandProfile {
  timesteps: string[];
  demand: Record<string, number[]>;
}

interface ElectricityPriceCurve {
  timesteps: string[];
  price: number[];
}

// ── thermasim MPC 仿真 ──
interface ControlCommand {
  timestep: number;
  dispatch: Record<string, Record<string, number>>;
  storageCharge: Record<string, Record<string, number>>;
  storageDischarge: Record<string, Record<string, number>>;
}

interface Observation {
  timestep: number;
  indoorTemp: Record<string, number>;
  returnTemp: Record<string, number>;
  actualFlow: Record<string, number>;
  storageSoc: Record<string, Record<string, number>>;
  supplyTemp: Record<string, number>;
  noiseFlags?: { tempDrift?: string[]; flowFrozen?: string[]; socJump?: string[] };
}

// ── 仿真配置 ──
interface SimConfig {
  city: string;
  sources: { tech: string; capacityMw: number }[];
  storage: { type: string; capacityMwh: number }[];
  heatingSeason: { start: string; end: string };
}
```

### 1.3 `tsconfig.json`

**Tier 1**：启用 `noUncheckedIndexedAccess: true`（代码已防御性使用 optional chaining，行为符合预期）。

---

## 2. 全局布局（`app/layout.tsx`）

### Tier 1

- 保持现有 Header + TabNav + `<main>` 结构不变
- 新增 LLM 侧边抽屉（见 §7）渲染在 layout 层，和 TabNav 同级
- 右下角固定浮动按钮 `💬`，点击从右侧滑入抽屉面板（宽度 ~400px）
- 抽屉状态跨页面保持

---

## 3. Scenario 页面（`/scenario`）

### Tier 1

**分段表单编辑器**取代纯 JSON textarea：

```
┌─ 场景管理 ────────────────────────────────────────────┐
│  [新建场景]  [上传 JSON/YAML]                          │
│                                                        │
│  ┌─ 场景列表 ─────────────────────────────────────┐   │
│  │ default-001  北方大城市改造    [编辑] [删除]     │   │
│  │ small_city   北方小城清洁化    [编辑] [删除]     │   │
│  │ southern     南方新建          [编辑] [删除]     │   │
│  └─────────────────────────────────────────────────┘   │
│                                                        │
│  ┌─ 编辑面板（展开时）────────────────────────────┐   │
│  │ [meta] [spatial] [temporal] [economic]          │   │
│  │ [technologies] [JSON 原文]                       │   │
│  │                                                  │   │
│  │ ┌─ meta ────────────────────────────────────┐   │   │
│  │ │ 名称: [北方大城市改造        ]             │   │   │
│  │ │ 描述: [存量管网约束下的低碳...    ]         │   │   │
│  │ │ 标签: [改造] [北方] [CHP]  [+添加]         │   │   │
│  │ │ 预设: [▼ default]                          │   │   │
│  │ └────────────────────────────────────────────┘   │   │
│  │                                                  │   │
│  │ ┌─ spatial ─────────────────────────────────┐   │   │
│  │ │ zone_a [核心商业区]                        │   │   │
│  │ │   residential_heavy: 200栋, 8,000,000m²    │   │   │
│  │ │   commercial:        40栋, 2,000,000m²     │   │   │
│  │ │   siting: solar_max=50MW, water=false       │   │   │
│  │ │ [编辑] [删除]                               │   │   │
│  │ │ ...                                         │   │   │
│  │ │ [+ 添加 zone]                               │   │   │
│  │ │                                            │   │   │
│  │ │ 管段列表:                                   │   │   │
│  │ │ zone_a→zone_b  DN400  既有  [编辑] [删除]  │   │   │
│  │ │ [+ 添加管段]                               │   │   │
│  │ └────────────────────────────────────────────┘   │   │
│  │                                                  │   │
│  │ ┌─ temporal ────────────────────────────────┐   │   │
│  │ │ 采暖季: [11-15] 至 [03-01]                 │   │   │
│  │ │ 时间步长: [1] h  典型日数: [12]             │   │   │
│  │ └────────────────────────────────────────────┘   │   │
│  │                                                  │   │
│  │ ┌─ economic ────────────────────────────────┐   │   │
│  │ │ 折现率: [5]%                               │   │   │
│  │ │ 天然气: [200]  生物质: [180]  煤: [120]     │   │   │
│  │ │  CNY/MWh    CNY/MWh    CNY/MWh              │   │   │
│  │ │ 电价: [600] CNY/MWh  碳价: [0] CNY/tCO₂    │   │   │
│  │ └────────────────────────────────────────────┘   │   │
│  │                                                  │   │
│  │ ┌─ technologies ────────────────────────────┐   │   │
│  │ │ 热源: ☑ coal_chp  ☑ gas_boiler            │   │   │
│  │ │       ☑ air_source_hp  ☑ solar_thermal     │   │   │
│  │ │       ☐ biomass_boiler  ...                │   │   │
│  │ │ 储热: ☑ water_tank  ☐ pit_storage          │   │   │
│  │ │       ☐ borehole  ☐ aquifer                │   │   │
│  │ └────────────────────────────────────────────┘   │   │
│  │                                                  │   │
│  │ [保存]  [取消]                                   │   │
│  └──────────────────────────────────────────────────┘   │
└──────────────────────────────────────────────────────────┘
```

- 表单与内部 Scenario state 双向同步
- 保留 "JSON 原文" tab 供高级用户直接编辑
- YAML 上传通过 Content-Type 自动识别（后端已支持）
- 三态：加载中 / 空列表 / 错误 + 重试

### Tier 2

- thermasim `/scenario/generate` 集成：输入城市坐标 + building mix → 一键生成完整场景
- OPTICS 自动分区建议 UI（地图渲染簇着色 → 拖拽合并/拆分 → 确认）
- 画布拖拽编辑：管网节点、热源站 ▲、储热站 ■ 在拓扑图上可视化放置和连线
- YAML 下载导出

---

## 4. Optimize 页面（`/optimize`）

### Tier 1

**布局层级**：拓扑全貌（全局认知）→ 管径表（细节）→ 图表网格（维度分解）。

```
┌─ 优化计算 ────────────────────────────────────────────┐
│                                                        │
│  ┌─ 控制面板 ─────────────────────────────────────┐   │
│  │ 选择场景: [▼ default-001]                       │   │
│  │ ☐ 计算 Pareto 前沿  (点数: [10])                │   │
│  │ [开始优化]                                       │   │
│  └─────────────────────────────────────────────────┘   │
│                                                        │
│  ┌─ 进度面板（求解中）────────────────────────────┐   │
│  │ ▓▓▓▓▓▓▓▓▓▓▓▓░░░░░░░░ 68%                        │   │
│  │ 阶段: 投资 LP 求解完成 → 运行 LP 求解中...       │   │
│  │ 耗时: 12.3s  变量: ~250K  状态: optimal          │   │
│  └─────────────────────────────────────────────────┘   │
│                                                        │
│  ═══════════ 结果（求解完成后）═══════════════════    │
│                                                        │
│  ┌─ KPI 条 ──────────────────────────────────────┐   │
│  │ [最优解] 目标:1,234.5万元 LCOH:85CNY/MWh       │   │
│  │ 排放:12.3万tCO₂ 可再生:24.1% 耗时:32.1s         │   │
│  └─────────────────────────────────────────────────┘   │
│                                                        │
│  ┌─ 管网拓扑全局图 ──────────────────────────────┐   │
│  │  (只读 NetworkEditor)                           │   │
│  │  节点标注 zone 名 + 总负荷                       │   │
│  │  管段标注 直径/设计流量                          │   │
│  │  热源站 ▲ 储热站 ■ 位置标记                     │   │
│  └─────────────────────────────────────────────────┘   │
│                                                        │
│  ┌─ 管径选型表 ──────────────────────────────────┐   │
│  │ 管段(起→止)   管径  设计流量  利用率  年化成本  │   │
│  │ zone_a→zone_b DN400  82MW     87%    ¥12.3万  │   │
│  │ zone_a→zone_c DN300  42MW     73%    ¥8.1万   │   │
│  │ ...                                             │   │
│  └─────────────────────────────────────────────────┘   │
│                                                        │
│  ┌─ 装机容量 ──────────┬── 调度概览 ──────────────┐   │
│  │ [CapacityChart]      │ [DispatchChart]           │   │
│  └──────────────────────┴────────────────────────────┘   │
│                                                        │
│  ┌─ 能流 Sankey ───────┬── 成本分解 ──────────────┐   │
│  │ [SankeyChart]        │ [CostChart]               │   │
│  └──────────────────────┴────────────────────────────┘   │
│                                                        │
│  [查看完整仪表盘 →]                                    │
└────────────────────────────────────────────────────────┘
```

**Tier 1 图形清单**：

| 图 | 复用组件 | 说明 |
|----|---------|------|
| KPI 条 | 内联 | 状态标签 + 4 核心数字 |
| 管网拓扑 | NetworkEditor（只读） | 节点标注 zone 名，管段标注直径/设计流量，热源站/储热站标记 |
| 管径表 | 新组件 | pipe_id、from→to、diameter、max_flow、利用率%、年化成本 |
| 装机容量 | CapacityChart | 堆叠柱状，复用 |
| 调度概览 | DispatchChart | 堆叠面积，典型日 24h 预览，复用 |
| 能流 Sankey | SankeyChart | 简化版，复用 |
| 成本分解 | CostChart | 环形/柱状，复用 |

**Tier 1 功能**：
- 进度轮询：每 2s `GET /optimize/status/{id}` 或 SSE，显示阶段名和耗时
- 三阶段进度条：投资 LP → 运行 LP → 后处理
- 每个图表卡片独立错误边界——某图表数据缺失不导致整页崩溃
- Forge 预览：只读管网拓扑图 + 管径选型表

### Tier 2

- Pareto 散点图在本页内嵌可交互，点击点直接切换展示对应方案
- 水力校核结果：红绿管段脉冲动画，播放收敛序列
- 站址标记 + 分类标签在拓扑图上叠图展示

---

## 5. Dashboard 页面（`/dashboard`）

### Tier 1

```
┌─ 结果仪表盘 ───────────────────────────────────────────┐
│                                                         │
│  ┌─ 场景选择 + 方案切换 ──────────────────────────┐   │
│  │ 场景: [▼ default-001]                            │   │
│  │ Pareto方案: [◄ 3/10 ►] cost=1234万 em=12.3万    │   │
│  └──────────────────────────────────────────────────┘   │
│                                                         │
│  ┌─ 9 图表网格（2列）─────────────────────────────┐   │
│  │                                                  │   │
│  │ [1] 装机容量   [2] 调度出力                      │   │
│  │ [3] 成本构成   [4] 排放对比                      │   │
│  │ [5] 储热SOC    [6] Pareto前沿                    │   │
│  │ [7] 能流Sankey [8] 负荷持续曲线                  │   │
│  │ [9] 热力图 (全宽)                                │   │
│  └──────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────┘
```

**Tier 1 要点**：
- 9 图表全部绑定 `OptimizeResult` 真实数据，无硬编码空数组
- CMV 联动：点选 ParetoChart 散点 → 全部图表同步切换到该方案数据
- 三态完备：loading（骨架屏占位）→ error（重试按钮）→ data（图表渲染）
- 每个图表卡片独立错误边界

**三态规范**：

| 状态 | 视觉 | 行为 |
|------|------|------|
| loading | 骨架屏（灰色脉冲占位块，形状近似目标图表） | 无交互 |
| error | 卡片内红色边框 + 错误消息 + 重试按钮 | 仅该卡片重试，不影响其他 |
| empty | 卡片内灰色文字 "暂无数据" | 图表区域留空 |
| data | 正常渲染 | 全交互 |

### Tier 2

- GIS 地图视角切换开关（替代部分图表的位置展示）
- HI 热力图 + 密度热力图附加在图表网格中

---

## 6. MPC 页面（`/mpc`）

### Tier 1

**默认模式**：thermasim 以恒定供应参数独立运行，由昼夜节律和天气变化驱动。用户可打开 `[连接 MPC]` 开关接入 thermanexus 优化控制。

```
┌─ MPC 仿真 ─────────────────────────────────────────────┐
│                                                        │
│  ┌─ thermasim 实时状态 ───────────────────────────┐   │
│  │                                                  │   │
│  │  室外温度: -5.2°C  ☀ 昼  1月15日 14:00         │   │
│  │  供热模式: 恒定供应 (CHP 300MW + 热泵 200MW)    │   │
│  │  子步: 1,247/8,760   [连接 MPC]  ○ 关          │   │
│  │                                                  │   │
│  │  ┌─ 供水温度曲线 ───┬── 室内温度散点 ───────┐   │   │
│  │  │ 折线图，当前步   │  散点图，zone×颜色      │   │   │
│  │  │ 高亮竖线         │  舒适带 [18,22] 背景    │   │   │
│  │  └──────────────────┴────────────────────────┘   │   │
│  │  ┌─ 管网热流分布 ───┬── 储热分层剖面 ───────┐   │   │
│  │  │ 柱状图，管段×流量│  堆叠柱，层温度         │   │   │
│  │  └──────────────────┴─────────────────────────┘   │   │
│  └──────────────────────────────────────────────────┘   │
│                                                        │
│  ┌─ 连接 MPC 后展开 ──────────────────────────────┐   │
│  │  [连接 MPC]  ● 开                                │   │
│  │                                                  │   │
│  │  ┌─ MPC 控制面板 ───────────────────────────┐   │   │
│  │  │ 场景: [▼ default-001]                     │   │   │
│  │  │ 模式: ○ LP (精确)                         │   │   │
│  │  │ [开始]  [▶/⏸]  速度: [1×]  步: 42/168    │   │   │
│  │  └───────────────────────────────────────────┘   │   │
│  │                                                  │   │
│  │  ┌─ KPI ────────────────────────────────────┐   │   │
│  │  │ 总成本  总排放  遗憾度  舒适满足率         │   │   │
│  │  └───────────────────────────────────────────┘   │   │
│  │                                                  │   │
│  │  ┌─ 调度出力 ───┬── 室内温度 ───┬── 储热SOC ─┐ │   │
│  │  │ 堆叠面积      │  折线+舒适带  │  充放轨迹   │ │   │
│  │  │ 历史实线/预测虚线                        │   │   │
│  │  └──────────────┴──────────────┴──────────────┘ │   │
│  └──────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────┘
```

**Tier 1 要点**：
- 默认：thermasim 恒定供应独立运行。用户选择预设热源组合 + 储热配置，仿真以昼夜和天气节律自动推进
- 展示 4 张图表：供水温度、室内温度散点（舒适带背景）、管网热流、储热分层
- 昼夜/天气指示器：当前时刻、室外温度、太阳辐射
- `[连接 MPC]` 开关：打开后 thermanexus MPC 每 1h 发送 ControlCommand 给 thermasim，thermasim 返回 Observation 后 MPC 重优化
- 连接 MPC 后展开 3 面板（调度/温度/SOC），历史实线 + 预测虚线区分
- 关闭开关 → 恢复恒定供应模式
- 滑块和回放控件适用于两种模式

### Tier 2

- NN 模式（需后端 ONNX 模型就绪）
- 传感器噪声/故障注入开关
- 双服务交互细节动画（ControlCommand → Observation 循环可视化）
- 异构模型对比面板（thermanexus 1R1C vs thermasim 全 RC 网络偏差量化）

---

## 7. Dev 调试页面（`/dev`）

纯 HTML 元素构成的调试工具页，提供 API 探针、数据检查、状态速览。零图表组件依赖——确保调试时不会因组件 bug 误判数据问题。

### Tier 1

```
┌─ Dev 调试 ─────────────────────────────────────────────┐
│                                                        │
│  ┌─ 快捷操作 ─────────────────────────────────────┐   │
│  │ [列出所有场景]  [后端健康检查]  [检查 ONNX]      │   │
│  └────────────────────────────────────────────────┘   │
│                                                        │
│  ┌─ API 探针 ─────────────────────────────────────┐   │
│  │ 端点: [▼ GET /scenario             ]            │   │
│  │ 参数: [___________________________] (JSON body)  │   │
│  │ [发送]                                            │   │
│  │                                                    │   │
│  │ 状态: 200 OK  耗时: 23ms                           │   │
│  │ ┌─ 响应 ───────────────────────────────────┐      │   │
│  │ │ [                                       ] │      │   │
│  │ │   (格式化 JSON, 语法高亮, 可折叠)         │      │   │
│  │ │                                         │      │   │
│  │ └─────────────────────────────────────────┘      │   │
│  └────────────────────────────────────────────────┘   │
│                                                        │
│  ┌─ 场景 JSON 校验器 ────────────────────────────┐   │
│  │ ┌─ 输入 ────────────┬── 结果 ──────────────┐  │   │
│  │ │ [粘贴 JSON...]     │ ✓ 校验通过            │  │   │
│  │ │                    │ 或:                   │  │   │
│  │ │                    │ ✗ meta.id: 缺失      │  │   │
│  │ │                    │ ✗ spatial.zones[0]:  │  │   │
│  │ │                    │   building_archetypes│  │   │
│  │ │                    │   不能为空            │  │   │
│  │ └───────────────────┴───────────────────────┘  │   │
│  └────────────────────────────────────────────────┘   │
│                                                        │
│  ┌─ 当前状态速览 ────────────────────────────────┐   │
│  │ 场景数: 3  最近优化: default-001 (optimal)     │   │
│  │ backend: ● thermanexus:8000  ● thermasim:8001  │   │
│  │ ONNX 模型: load_forecast ✓  mpc_policy ✗       │   │
│  └────────────────────────────────────────────────┘   │
└────────────────────────────────────────────────────────┘
```

**功能要点**：

| 功能区 | 实现方式 | 说明 |
|--------|---------|------|
| 快捷操作 | `<button>` × 3 | 一键触发常用 API 查询 |
| API 探针 | `<select>` + `<textarea>` + `<button>` + `<pre>` | 端点下拉（列出全部 10+4 端点），参数区（JSON），响应区（`JSON.stringify(data, null, 2)` 格式化） |
| 状态栏 | 内联 `<span>` | HTTP 状态码 + 耗时（绿色 2xx、黄色 4xx、红色 5xx） |
| JSON 校验器 | 双 `<textarea>` | 左：输入 → `JSON.parse` → 本地 schema 快速检查（无后端依赖）；右：结果 + 错误明细 |
| 状态速览 | `<dl>` 列表 | 每次操作后自动刷新（轮询 `/health` + `/scenario`） |

**实现**：单文件 `app/dev/page.tsx`，`"use client"`，~250 行。纯 `<div>` + `<pre>` + `<textarea>` + `<select>` + `<button>`，无图表组件 import。

### Tier 2

无增量。调试工具在 Tier 1 已达完整可用状态。

---

## 8. LLM 协驾（全局侧边抽屉）

### 架构

- 不在路由中——由 `app/layout.tsx` 渲染，所有页面可用
- 右下角固定浮动按钮 `💬`，点击从右侧滑入抽屉（宽度 ~400px）
- 抽屉内是完整聊天界面
- 抽屉状态（开/关、消息历史）跨页面保持——切换 tab 不丢失对话
- 视口宽时推挤主内容、窄时叠加

### Tier 1

```
┌─ 页面内容 ──────────────────────┬── LLM 抽屉 ──────┐
│                                  │                    │
│   (任何页面正常使用)             │ [System] 我是     │
│                                  │ 优化助手...       │
│                                  │                    │
│                                  │ [User] zone_b     │
│                                  │ 太阳能增加到60MW? │
│                           [💬] ← │                    │
│                                  │ [Assistant]       │
│                                  │ 分析中...         │
│                                  │ ┌─Tool Call────┐  │
│                                  │ │modifyCapacity │  │
│                                  │ │✓ 已完成       │  │
│                                  │ └──────────────┘  │
│                                  │                    │
│                                  │ [输入...]  [发送] │
│                                  │                    │
│                                  │ 当前场景:         │
│                                  │ default-001       │
│                                  │ [新建对话][清空]  │
└──────────────────────────────────┴────────────────────┘
```

- 聊天界面：消息列表（system/user/assistant）+ tool call 卡片 + 输入框
- 12 个写工具基础实现（`lib/scenario-tools.ts`）：前端接收 tool_call → 本地执行（CRUD 场景参数、触发优化）→ 返回结果给 LLM
- 后端 `/llm/chat` 代理（已有占位端点，需补实际 LLM API 调用）
- 当前场景绑定
- 消息持久化到 localStorage（key = `llm-chat-{scenarioId}`）

**12 写工具清单**（`lib/scenario-tools.ts`）：

| # | 工具名 | 功能 |
|---|--------|------|
| 1 | `addSource` | 添加热源 |
| 2 | `removeSource` | 移除热源 |
| 3 | `modifyCapacity` | 修改热源容量 |
| 4 | `modifyStorage` | 修改储热参数 |
| 5 | `modifyPipe` | 修改管段参数 |
| 6 | `modifyEconomicParam` | 修改经济参数 |
| 7 | `modifyComfort` | 修改舒适度设定 |
| 8 | `runOptimize` | 触发优化计算 |
| 9 | `compareResults` | 对比两次优化结果 |
| 10 | `explainResult` | 解释优化结果 |
| 11 | `diagnoseInfeasibility` | 诊断不可行性 |
| 12 | `suggestImprovement` | 建议改进方案 |

### Tier 2

- 5 个读工具扩展（`lib/scenario-tools.ts`）：
  - `read_objective`、`read_dual_values`、`read_pareto_frontier`、`read_infeasibility_report`、`read_capacity_summary`
- 四类闭环工作流：解释 → 建议 → 迭代 → 诊断
- LLMSettings：模型选择（偏好持久化）
- LLMDiff：before/after 场景差异可视化
- 多会话历史管理

---

## 9. 组件与文件清单

### 新建文件

| 文件 | Tier | 说明 |
|------|------|------|
| `components/nav/LLMDrawer.tsx` | 1 | LLM 侧边抽屉容器 + 浮动按钮 |
| `components/llm/LLMChat.tsx` | 1 | 聊天消息列表 + ToolCallCard + 输入框 |
| `components/llm/ToolCallCard.tsx` | 1 | 工具调用结果卡片 |
| `lib/llm.ts` | 1 | function calling loop |
| `lib/scenario-tools.ts` | 1 | 12 写工具定义 (Zod + JSON Schema + exec) |
| `components/charts/PipeSizingTable.tsx` | 1 | 管径选型表（optimize 页用） |
| `components/mpc/ThermasimView.tsx` | 1 | thermasim 独立仿真 4 图表 + 昼夜指示器 |
| `components/mpc/MPCConnectionPanel.tsx` | 1 | [连接 MPC] 开关 + 控制面板展开区 |
| `app/dev/page.tsx` | 1 | Dev 调试页面（API 探针 + JSON 校验 + 状态速览） |
| `components/llm/LLMSettings.tsx` | 2 | 模型选择 |
| `components/llm/LLMDiff.tsx` | 2 | 场景修改前后对比 |
| `components/network/GISMapView.tsx` | 2 | MapLibre GL JS 地图叠加层 |
| `components/charts/HIHeatmap.tsx` | 2 | 均一性指数热力图 |
| `components/charts/DensityHeatmap.tsx` | 2 | 建筑密度热力图 |

### 修改文件

| 文件 | Tier | 改动 |
|------|------|------|
| `app/layout.tsx` | 1 | 新增 LLMDrawer 渲染 + 浮动按钮 |
| `app/page.tsx` | 1 | 无改动 |
| `app/scenario/page.tsx` | 1 | 分段表单编辑器取代 JSON textarea |
| `app/optimize/page.tsx` | 1 | 拓扑图优先布局 + 进度轮询 + 图表内嵌 |
| `app/dashboard/page.tsx` | 1 | 真实数据绑定 + CMV 联动 + 三态完备 |
| `app/mpc/page.tsx` | 1 | thermasim 默认模式 + MPC 连接开关 |
| `lib/api.ts` | 1 | 新增 thermaim 4 个端点 |
| `types/scenario.ts` | 1 | 新增 thermaim 类型 (~80 行) |
| `next.config.ts` | 1 | 新增 `/api/sim` rewrite |
| `tsconfig.json` | 1 | 启用 `noUncheckedIndexedAccess` |
| `components/network/NetworkEditor.tsx` | 1+2 | T1: 只读模式支持 + 节点/管段标注；T2: 水力动画 |
| `components/charts/*.tsx` (9 个) | 1 | 完善 props → Recharts 数据绑定 |

---

## 10. 数据流与状态管理

### 页面级状态模式

```typescript
// 每个页面遵循统一的状态机模式
type PageState<T> =
  | { phase: "loading" }
  | { phase: "error"; message: string }
  | { phase: "empty" }                        // 列表为空但非错误
  | { phase: "data"; data: T };

// 三态渲染
function renderPage<T>(state: PageState<T>, renderData: (data: T) => JSX.Element) {
  switch (state.phase) {
    case "loading":  return <Skeleton />;
    case "error":    return <ErrorCard message={state.message} onRetry={...} />;
    case "empty":    return <EmptyState />;
    case "data":     return renderData(state.data);
  }
}
```

### 组件通信

- 页面调用 `lib/api.ts` → 存入 page-level state → props 传给子组件
- 组件不直接 fetch
- LLM 抽屉通过 layout-level state（或 context）跨页面保持
- CMV 联动通过 dashboard page state 的 `selectedParetoIndex` → 全部图表 props 更新

---

## 11. 错误处理

### API 层

```typescript
// lib/api.ts — 统一错误包装
async function apiFetch<T>(url: string, options?: RequestInit): Promise<T> {
  const res = await fetch(url, options);
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new ApiError(res.status, body.detail || res.statusText, body.error_code);
  }
  return res.json();
}

class ApiError extends Error {
  constructor(public status: number, message: string, public code?: string) {
    super(message);
  }
}
```

### 组件层

- 每个图表卡片独立错误边界（React error boundary 或 try-catch in render）
- 页面级错误不阻塞导航——TabNav 始终可用

---

## 12. 测试

### Tier 1

| 测试类型 | 目标 | 工具 |
|---------|------|------|
| 组件渲染 | 每组件给定 mock 数据不崩溃 | Vitest + Testing Library |
| 三态覆盖 | loading / error / empty / data 四种状态均有测试 | Vitest |
| API mock | `lib/api.ts` 各端点参数正确 | Vitest + msw |
| E2E 冒烟 | 场景上传 → 优化 → dashboard → MPC | Playwright (Sprint 3) |
| 类型检查 | `tsc --noEmit` 零错误 | tsc |

### Tier 2

- LLM 工具链集成测试（mock LLM 响应 + 工具调用往返）
- thermasim 双服务交互集成测试
- 视觉回归测试（图表渲染截图对比）

---

## 13. Tier 汇总

| | 项数 | TS 行数（估） | 关键产出 |
|---|------|-------------|---------|
| Tier 1 | 21 | ~2,050 | 四页功能完善 + `/dev` 调试页、双后端 API、thermasim 独立仿真、LLM 抽屉界面、三态完备 |
| Tier 2 | 10 | ~1,100 | GISMapView、水力动画、HI/密度热力图、LLM 读写闭环、thermasim↔MPC 双服务、自动分区 UI |

**总估算**：~3,150 行 TypeScript（净新增 + 修改）。

---

*前端 Tier 1+2 实现规格 · 2026-06-20*
