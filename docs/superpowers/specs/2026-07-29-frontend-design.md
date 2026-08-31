# 前端重新设计 Spec

> Generated: 2026-07-29 | Author: Claude + 用户协作
> Status: Draft — 待用户审核

## 1. 设计原则

用户提出的三原则，作为本设计的硬约束：

1. **地图优先** — 所有操作在地图上显示（建筑、道路、管网、热源、储热），包括手动拖拽/编辑
2. **决策联动** — 筛选器/Pareto 点/时间轴切换时，管网分布、热源配置、图表数据同步更新
3. **工程可信** — 异常点及其原因可见（压力超限、温度越限、容量不足等）

## 2. 验证叙事（三层递进）

首版核心叙事是"数学最优 → 时序可行 → 物理正确"的三层验证：

| 层 | 算法 | Tab | 验证什么 |
|----|------|-----|---------|
| 投资规划 | Investment LP | 方案 | 容量决策是否经济最优 |
| 运行调度 | Operation LP | 方案 | 逐时出力是否时序可行 |
| 物理校验 | RC + 非线性水力仿真 | 校验 | 结果是否物理正确 |

第三层（物理校验）是核心差异化：LP 数学最优 ≠ 物理可行。通过异构仿真验证，证明优化结果真正可工程落地，而非仅数学游戏。

MPC 实时控制（NN 加速 + LP fallback）为后续增强模块，依赖 ONNX 模型，不计入首版。

## 3. 平台约束

- **仅桌面网页**（≥1280px），不考虑平板/移动端
- 竞赛答辩场景：评委在桌面浏览器操作 demo

## 3. 技术栈

| 层 | 技术 | 用途 |
|----|------|------|
| 框架 | Next.js 16 App Router + React 19 + TypeScript (strict) | 应用框架 |
| 地图渲染 | deck.gl ^9.3 + maplibre-gl ^5.24 + pmtiles | 3D 建筑、管网、流动画 |
| 几何计算 | turf.js | 编辑时距离/缓冲/相交计算 |
| 交互编辑 | 自定义 deck.gl Layer | 管网拖拽/画线 |
| 图表 | Recharts | 调度曲线、成本分解、Pareto |
| 状态管理 | Zustand | 单一状态源（决策联动核心） |
| 样式 | Tailwind CSS | 原子化样式 |

**选择理由**：
- deck.gl 擅长大数据量 GPU 渲染（543K 建筑）+ 3D 挤出 + 流动画
- maplibre 原生支持 pmtiles 矢量瓦片
- turf.js 解决管网编辑的几何计算（管段长度、碰撞检测、节点捕捉）
- Zustand 比 Context 性能好，比 Redux 轻量，适合单一状态源模式

## 4. 架构

### 4.1 目录结构

```
/app
  /layout.tsx                ← 根布局（永远不卸载）
    ├── TopBar               ← 顶栏（场景选择 | 版本 | 演示/专家）
    ├── TaskNav              ← 5 Tab 任务导航
    ├── MapCanvas            ← 地图画布（持久化，路由切换不刷新）
    ├── FloatingPanel        ← 浮动面板（随路由/状态变化）
    └── BottomTimeAxis       ← 底部时间轴（运行/校验时浮现）

  /page.tsx                  ← /prepare（准备）
  /topology/page.tsx         ← /topology（拓扑编辑）
  /solve/page.tsx            ← /solve（求解中心）
  /plan/page.tsx             ← /plan（投资+运行方案）
  /validate/page.tsx         ← /validate（仿真校验）

/components
  /canvas/MapCanvas.tsx      ← 地图画布主组件
  /canvas/layers/            ← deck.gl 自定义 Layer
  /nav/TaskNav.tsx           ← 任务导航
  /panels/                   ← 各 Tab 的浮动面板
  /charts/                   ← 图表组件
  /editing/                  ← 管网编辑交互

/store/useAppStore.ts        ← Zustand 全局状态
/lib/api.ts                  ← API 客户端（扩展）
/types/                      ← TS 接口
```

### 4.2 路由策略

- 5 个任务 = 5 个独立 Route（`/prepare`, `/topology`, `/solve`, `/plan`, `/validate`）
- 地图画布在 Layout 层 → 路由切换时地图不刷新（保持空间认知）
- URL = 当前任务状态（可书签、可分享、浏览器前进/后退自然工作）

### 4.3 数据流

```
用户操作（拖滑块/点 Pareto/切时间/选筛选器）
    ↓
Zustand action 更新状态
    ↓
┌─────────────────────────────────────────┐
│  MapCanvas 订阅 → 更新图层（地图优先）    │
│  FloatingPanel 订阅 → 更新图表/参数      │
│  BottomTimeAxis 订阅 → 更新滑块位置      │
└─────────────────────────────────────────┘
```

所有组件订阅同一个 Zustand store → 任一状态变化，地图+面板同步响应（决策联动）。

## 5. 状态管理

### 5.1 Zustand Store 结构

```typescript
interface AppState {
  // 导航
  activeTab: 'prepare' | 'topology' | 'solve' | 'plan' | 'validate';

  // 场景
  scenarioId: string;
  scenarioMeta: ScenarioMeta | null;
  dataQuality: DataQualityReport | null;

  // 优化结果
  result: OptimizeResult | null;
  paretoPoints: ParetoPoint[];
  selectedParetoIdx: number;

  // 决策联动
  carbonPrice: number;
  currentTime: number;           // 时间轴位置 [0, T-1]
  playbackSpeed: number;         // 播放速度
  isPlaying: boolean;

  // 地图交互
  filters: FilterState;
  highlightDevice: string | null;
  selectedPipe: PipeFlow | null; // 弹窗用
  selectedNode: NetworkNode | null;
  editMode: boolean;             // 拓扑编辑模式
  unsavedChanges: boolean;

  // 求解进度
  solveProgress: SolveProgress | null;

  // 异常
  anomalies: Anomaly[];

  // 仿真对比
  simulationResult: SimulationResult | null;
  stressTestScenario: string | null;

  // Actions
  setTab: (tab: Tab) => void;
  selectParetoPoint: (idx: number) => void;
  setTime: (t: number) => void;
  togglePlay: () => void;
  setFilter: (f: Partial<FilterState>) => void;
  selectPipe: (p: PipeFlow | null) => void;
  selectNode: (n: NetworkNode | null) => void;
  toggleEditMode: () => void;
  // ...
}
```

## 6. 地图画布

### 6.1 图层结构（z-order 从底到顶）

| Layer | 内容 | deck.gl Layer |
|-------|------|---------------|
| 7 | 异常高亮（⚠ 红闪管段 + ⚠ 橙标建筑） | 自定义 |
| 6 | 交互层（选中管段/节点高亮 + 拖拽预览） | 自定义 |
| 5 | 流动画（热流粒子 — Phase 2） | TripsLayer |
| 4 | 管网（线宽∝管径，颜色∝流量/压降） | PathLayer |
| 3 | 设备（热源☐ + 储热●） | ScatterplotLayer |
| 2 | 建筑（3D 体量，颜色∝分区/年代） | GeoJsonLayer |
| 1 | 底图（pmtiles 矢量瓦片） | maplibre |

### 6.2 各 Tab 地图模式

| Tab | 激活图层 | 地图表现 | 交互 |
|-----|---------|---------|------|
| 准备 | 建筑 + 设备 | 区域完整度热力 | 点击 zone 看参数 |
| 拓扑 | 全部 | 编辑模式（管网可拖拽/画线） | 拖拽 + 画线 + 属性面板 |
| 求解 | 建筑 + 设备 | 四阶段进度可视化 | 只读 |
| 方案 | 全部 + 流动画 | 容量布局 + 热流动画 + SOC | 点 Pareto + 时间轴 |
| 校验 | 全部 + 异常高亮 | 异常管段红闪 + 建筑橙标 | 点异常看原因 |

### 6.3 设备标记

```
热源（SquareMarker）:
  size ∝ sqrt(capacity)
  color = 类型（煤=灰, 气=蓝, 热泵=绿, 电=黄, 太阳能=橙）
  border = 是否超限（红=超限, 绿=正常）

储热（CircleMarker）:
  size ∝ capacity
  color = SOC（绿=高, 黄=中, 红=低）
  pulse animation = 正在充/放

需求节点（TriangleMarker）:
  color = 供热来源类型
  red flash = 供热不足
```

### 6.4 管网表现（Phase 1 vs Phase 2）

| | Phase 1（干线） | Phase 2（完整管网） |
|--|----------------|-------------------|
| 数据源 | capacities[source][zone] | hydraulic API per-pipe |
| 线型 | 热源→zone 中心直线 | 实际管道路径 |
| 线宽 | ∝ 流量等级 | ∝ 管径 mm |
| 颜色 | ∝ 热源类型 | ∝ 流速/压降等级 |
| 动画 | 无 | 流向粒子（TripsLayer） |
| 异常 | 无 | 超限管段红闪 |
| 点击 | 显示 zone 供需 | 显示 DN/流量/压降/投资 |

## 7. 浮动面板

### 7.1 布局原则

- 右侧浮动，可拖拽/折叠
- 宽度 360px（展开）/ 48px（折叠为图标）
- 不挤压地图（overlay 模式）
- 按需出现（不是每个 Tab 都需要面板）

### 7.2 各 Tab 面板内容

**准备 Tab** — 参数配置：碳价滑块、供热季日期、技术开关、数据完整度

**拓扑 Tab** — 属性抽屉（选中设备时出现）：容量、效率、排放因子、位置拖拽

**求解 Tab** — 进度 + 日志：4 阶段进度条、最优间隙、可展开日志

**方案 Tab** — Pareto + 时间轴：Pareto 散点图（点选）、选中方案指标、时间轴播放

**校验 Tab** — 异构验证（核心差异化）：
- LP vs 仿真对比：逐时出力曲线叠加（LP 实线 + 仿真虚线）
- 水力校核：per-pipe 流量/压力/流速，超限管段地图红色高亮
- 舒适度验证：室内温度时序，越限建筑橙色标注
- 压力测试：[极寒] [余热中断] [爆管] → 故障模拟 + 储热/热泵接管过程高亮
- 异常列表：点击定位到地图异常位置 + 显示原因 + 整改建议

### 7.3 浮动弹窗

点击管段/设备时，在点击位置弹出详情卡片：
- 管段：DN、流量、流速、压降、出口温度、热损、投资、超限建议
- 热源：类型、容量、效率、排放、位置
- 建筑：类型、年代、面积、U 值、供热来源

## 8. 后端 API 需求

### 8.1 新建 API

**`GET /api/network/{scenarioId}` — 管网拓扑 + 几何**

```typescript
interface NetworkResponse {
  nodes: [{ id: string; lon: number; lat: number; type: 'source' | 'demand' | 'junction' }];
  pipes: [{ 
    from: string; to: string;
    lengthM: number; diameterMm: number;
    path: [[number, number], ...];  // 管段几何
  }];
  heatSources: [{ id: string; lon: number; lat: number; capacityMw: number; type: string }];
  storage: [{ id: string; lon: number; lat: number; capacityMwh: number }];
  zones: [{ id: string; polygon: [[number, number], ...]; demandMw: number }];
}
```

**`POST /api/hydraulic` — 水力校核（per-pipe 结果）**

```typescript
// 请求
{ scenarioId: string; capacities: Record<sourceId, Record<zoneId, number>> }

// 响应
{
  pipes: [{
    from: string; to: string;
    flowMw: number; velocityMs: number; pressureDropBar: number;
    outletTempC: number; heatLossKw: number; diameterMm: number;
    isViolating: boolean;
    violationType: 'velocity' | 'pressure' | 'temperature' | null;
    suggestion: string;
  }];
  criticalPath: string[];
  totalPumpPowerKw: number;
}
```

**`POST /api/validate` — 仿真对比 + 压力测试（核心 API）**

```typescript
// 请求
{ scenarioId: string; stressTest?: 'extreme_cold' | 'waste_heat_failure' | 'pipe_break' }

// 响应
{
  hourly: [{
    time: number;
    lpDispatch: Record<sourceId, number>;
    simDispatch: Record<sourceId, number>;
    indoorTemp: Record<zoneId, number>;
    supplyTemp: number;
    returnTemp: number;
  }];
  comfort: {
    totalHours: number; violationHours: number; maxOvershootC: number;
    zones: Record<zoneId, { violationHours: number; minTemp: number; maxTemp: number }>;
  };
  stressTestResult: {
    scenario: string; survived: boolean;
    failureTime: number | null; recoveryTime: number | null; criticalDevice: string | null;
  } | null;
}
```

### 8.2 扩展现有 API

| API | 新增字段 |
|-----|---------|
| `/optimize` | comfortViolations 明细（每 zone 每小时的温度越限） |
| `/pareto` | 每个 Pareto 点包含完整的 capacities + dispatch |

### 8.3 后端改动工作量

| 优先级 | 改动 | 工作量 |
|--------|------|--------|
| P0 | 新建 `/network` API | 1 天 |
| P0 | 新建 `/hydraulic` API | 2 天 |
| P1 | 扩展 `/optimize` comfortViolations | 0.5 天 |
| P1 | 扩展 `/pareto` 每点含完整结果 | 0.5 天 |
| P2 | 新建 `/validate` API | 3 天 |

总计 ~7 人天。

## 9. 演示模式 vs 专家模式

| | 演示模式（默认） | 专家模式 |
|--|----------------|---------|
| 碳约束 | 滑块（粗调） | 数字输入 + 滑块 |
| 求解器 | 隐藏（自动 HiGHS） | 可选求解器 + 容差 |
| 管网 | 显示流量/颜色 | + 显示管径/压降/热损数字 |
| 建筑 | 颜色=分区 | + 显示 U 值/年代/面积 |
| 日志 | 折叠/隐藏 | 展开，可复制 |
| 单位 | 隐藏 | 始终显示 |

实现：一个 `expertMode` boolean + 条件渲染。

## 10. 加载 + 错误状态

- **加载中**：地图骨架屏 + 面板进度条
- **错误**：保持上次成功状态 + 顶部红色错误条 + [重试]
- **空数据**：地图提示 + 空状态插图 + 操作引导

## 11. 配色方案（Viridis 色阶）

```
热源类型：
  coal_chp        #440154  深紫
  gas_boiler      #3b528b  蓝
  air_source_hp   #21918c  青
  water_source_hp #5ec962  绿
  solar_thermal   #fde725  黄
  biomass         #31688e  深蓝
  electric        #440154  紫

管网流量（低→高）：
  #440154 → #3b528b → #21918c → #5ec962 → #fde725

SOC（低→高）：
  #d73027 → #fc8d59 → #fee08b → #d9ef8b → #1a9850

异常：
  超限 #d73027 红
  警告 #fc8d59 橙
  正常 #1a9850 绿
```

## 12. 实现策略

**全新构建**（非渐进迁移），理由：
- 新架构（单页画布 + 浮动面板）与旧架构（多页导航）根本不同
- 6 周 deadline，全新构建比改造旧代码更可控
- 旧组件（9 图表、地图）作为参考，新组件按更干净的架构重写

### 实施路径

```
Phase 1 (Week 1-2): 地图壳 + "方案" Tab
  - MapCanvas（deck.gl + maplibre + pmtiles）
  - TaskNav（5 Tab）
  - 方案 Tab：Pareto 点选 + 时间轴 + 调度曲线
  - 验证：Pareto 点选 → 地图加载方案 → 时间轴播放

Phase 2 (Week 3-4): 补齐其余 Tab + 管网
  - 准备 Tab：参数面板
  - 拓扑 Tab：管网编辑（turf.js + 自定义 Layer）
  - 求解 Tab：4 阶段进度
  - 校验 Tab：异常列表 + 地图高亮
  - Phase 2 管网：per-pipe 流动画 + 点击详情

Phase 3 (Week 5-6): 仿真对比 + 打磨
  - 仿真对比（LP vs 仿真叠加）
  - 压力测试（极寒/余热中断/爆管）
  - 演示模式 + 专家模式
  - 端到端 demo 走查
```

## 13. 关键设计决策记录

| 决策 | 选择 | 理由 |
|------|------|------|
| 架构模式 | 单页画布 + 浮动面板 | 地图优先原则 |
| 路由策略 | 多 Route + 地图在 Layout | URL 可书签 + 地图不刷新 |
| 状态管理 | Zustand | 单一状态源 → 决策联动 |
| 地图库 | deck.gl + maplibre | 大数据量 + 3D + 流动画 |
| 编辑支持 | turf.js + 自定义 Layer | 几何计算 + 交互编辑 |
| 管网可视化 | Phase 1 干线 → Phase 2 完整 | 分步验证，降低风险 |
| 构建策略 | 全新构建 | 架构根本不同 |
| 平台 | 仅桌面网页 | 竞赛演示场景 |
| 数据来源 | 预载结果 + 可选实时求解 | 演示流畅 + 展示真实引擎 |
