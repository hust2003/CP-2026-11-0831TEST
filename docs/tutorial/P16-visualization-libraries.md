# P16: 可视化组件库——Recharts, Cytoscape.js, MapLibre GL JS, WebGPU

**受众**: 全体——面向已读 P14 (Next.js/TypeScript) 和 P15 (组件架构) 的团队成员
**关联包**: `frontend/components/charts/`, `frontend/components/network/`, `frontend/lib/onnx.ts`
**前置**: P14, P15
**字数**: ~3800 中文

---

## 1. 可视化全景——四库各司其职

ThermaNexus 前端使用四个可视化库，分别解决四类不同质的渲染需求。没有任何一个库能同时胜任这四种任务：统计图表的声明式组合、图论编辑器的交互操作、GIS 瓦片地图的高性能渲染、以及数千粒子实时流动的并行计算。四个库各负责一个垂直领域，通过共享的 page-level state 协同工作。

| 库 | 渲染目标 | 核心任务 | 在项目中的角色 |
|---|---|---|---|
| **Recharts** v3.8 | SVG (声明式) | 柱状图、面积图、折线图、饼图、散点图 | "把数字展示清楚"——9 张数据图表 |
| **Cytoscape.js** v3.34 | Canvas (命令式) | 图论节点-边可视化与拖拽编辑 | "让我编辑管网拓扑"——NetworkEditor |
| **MapLibre GL JS** (planned) | WebGL (GPU) | GIS 矢量瓦片地图叠加 | "告诉我设备在真实地图上的位置"——GISMapView |
| **WebGPU / Canvas 2D** (原生 API) | GPU 计算着色器 / Canvas | 粒子系统沿管段流动 | "给我看热量在管道中的流动"——FlowAnimation |

此外，**ONNX Runtime Web** (`onnxruntime-web` v1.26) 不属于可视化库，但浏览器端的神经网络推理是 MPC 演示模式的关键使能技术——它让 FlowAnimation 可以在不依赖后端的情况下，用本地 ONNX 模型生成的调度数据驱动动画。

**为什么不能用一个库解决所有问题？** 每个领域有根本不同的渲染范式：

- **统计图表**需要声明式 API：开发者说"画一个柱状图，X 轴是 zones，Y 轴是 MW"，库负责轴刻度、图例、tooltip。D3 的 scale 数学被封装在 `<BarChart>` 内部。
- **图编辑**需要命令式 API：节点可拖拽、边可点击、布局算法（force-directed, circle）需要直接操作图实例。Cytoscape.js 提供 `cy.add()`, `cy.edges().style()`, `cy.layout()` 等命令式方法——声明式组件无法表达"用户拖拽过程中节点位置实时变化"这种状态。
- **GIS 地图**需要 GPU 加速的瓦片渲染：百万级矢量要素的缩放和平移，只有 WebGL 能做到 60fps。MapLibre GL JS 内部使用 WebGL 渲染矢量瓦片，同时暴露 GeoJSON 叠加层的声明式 API。
- **粒子动画**需要逐帧循环：`requestAnimationFrame` 每 16ms 调用一次渲染函数，更新数千粒子的位置和速度。WebGPU 将粒子物理计算卸载到 GPU 计算着色器（compute shader），并行度为千级。

四个库的协同模式：

```
Page (holds all state)
  ├── NetworkEditor     ← pipes, onPipesChange    (Cytoscape.js)
  ├── GISMapView        ← pipes, coordinates      (MapLibre GL JS — planned)
  ├── FlowAnimation     ← pipes, flows, timestep  (WebGPU / Canvas 2D)
  └── 9 × Chart         ← OptimizeResult subsets  (Recharts)
```

NetworkEditor 和 FlowAnimation 通过 `pipes` 共享拓扑数据——用户在 NetworkEditor 中修改管段，`onPipesChange` 更新 page state 中的 `pipes`，FlowAnimation 接收新的 `pipes` 后重新生成粒子路径。两者不直接引用对方。

---

## 2. Recharts——声明式数据图表

### 2.1 库的哲学

Recharts 的核心理念是"React 组件即图表元素"。开发者不写绘制代码（无 `ctx.beginPath()`, 无 `d3.select()`），而是用 JSX 声明图表构成：

```tsx
<BarChart data={data}>
  <CartesianGrid strokeDasharray="3 3" />
  <XAxis dataKey="time" />
  <YAxis />
  <Tooltip />
  <Legend />
  <Bar dataKey="coal_chp" fill="#94a3b8" />
  <Bar dataKey="gas_boiler" fill="#ef4444" />
</BarChart>
```

这种模式对已掌握 React 的开发者来说零学习成本——`<Bar>` 就是 `props` 传入，`dataKey` 对应数据字段名，`fill` 就是颜色。底层 D3 的 scale 和布局计算自动完成。

**选择 Recharts 的理由**：(a) React-native——组件是 JSX，可直接组合到页面中，无桥接层；(b) 底层使用 D3 scale（数学正确性经过数十万项目验证）；(c) `<ResponsiveContainer>` 提供开箱即用的响应式——图表随容器宽度自适应，无需手动监听 `resize` 事件；(d) 完整的 TypeScript 类型定义（`@types/recharts` 内置于库）。

### 2.2 九个图表组件及其项目目的

项目中共 9 个图表组件，每个接收 `OptimizeResult` 的特定子集，转换数据后渲染。以下是它们的实际实现模式（摘录自 `frontend/components/charts/`）。

**CapacityChart** (`<BarChart>`): 展示各分区各技术的装机容量。分组柱状图——每组分一个 bar。回答："哪个区域最依赖 CHP？热泵占比多少？"

```tsx
// 数据转换：capacities[sourceId][zoneId] → [{ zone, coal_chp, gas_boiler, ... }]
const data = zoneIds.map((zone) => {
  const row: Record<string, number | string> = { zone };
  for (const src of sourceIds) {
    row[src] = capacities[src]?.[zone] ?? 0;
  }
  return row;
});
// 渲染：分组 bar，颜色按 source 映射
{sourceIds.map((src, i) => (
  <Bar key={src} dataKey={src} fill={COLORS[i % COLORS.length]} name={src} />
))}
```

**DispatchChart** (`<AreaChart>`): 逐时调度堆叠面积图。X 轴为时间步标签，Y 轴为各热源出力总和（全分区聚合），stackId 相同 → 自动堆叠。回答："供暖季何时 CHP 满载、何时热泵启动？"

```tsx
const data = timestepLabels.map((label, t) => {
  const row: Record<string, number | string> = { time: label };
  for (const src of sourceIds) {
    let sum = 0;
    for (const zone of zoneIds) sum += dispatch[src]?.[zone]?.[t] ?? 0;
    row[src] = sum;
  }
  return row;
});
// 渲染：stacked area
{sourceIds.map((src, i) => (
  <Area key={src} type="monotone" dataKey={src} stackId="1"
        fill={COLORS[i]} stroke={COLORS[i]} name={src} />
))}
```

**CostChart** (`<PieChart>`): 成本构成饼图。四项：CAPEX、燃料、电力、碳成本。值 <= 0 的项被过滤（不显示空扇区）。回答："什么驱动了总成本？"

```tsx
const data = [
  { name: "CAPEX", value: costBreakdown.capex },
  { name: "燃料", value: costBreakdown.fuel },
  { name: "电力", value: costBreakdown.electricity },
  { name: "碳", value: costBreakdown.carbon },
].filter((d) => d.value > 0);
// tooltip 格式化：数字 → 万元
<Tooltip formatter={(value) => `${(Number(value) / 1e4).toFixed(1)} 万元`} />
```

**EmissionChart** (`<BarChart>`): 多场景排放对比。双柱（总排放万tCO2 + 排放强度 tCO2/MWh），每个场景一组。用于对比不同政策情景的碳排放表现。

**StorageChart** (`<LineChart>`): 储热 SOC 时序。每条折线对应一个储热设备在一个分区的 SOC 变化（键名格式：`{storageId}·{zoneId}`）。`dot={false}` 减少视觉噪声（3000+ 数据点下每个点都画 marker 会糊成一片）。回答："储热是日循环还是季节性储热？"

**ParetoChart** (`<ScatterChart>`): 成本-碳排放散点图。X 轴 = 排放 (万tCO2)，Y 轴 = 成本 (万元)，气泡大小 ∝ 可再生能源占比。点可点击，触发 `onPointClick(index)` 回调——点击某个 Pareto 点后，Page 更新所有其他图表（CapacityChart、DispatchChart 等）为该点对应的解。这是 10 张图表中唯一有"向上通信"的组件。

```tsx
<Scatter data={data} fill="#3b82f6"
  onClick={(entry) => {
    const payload = entry as unknown as { index?: number };
    if (onPointClick && payload.index != null) onPointClick(payload.index);
  }}
  cursor="pointer"
/>
```

**SankeyChart** (SVG 手写，非 Recharts 原生): 能流桑基图。Recharts 不支持桑基图，因此该组件用原生 SVG `<path>` 和 `<rect>` 手写——贝塞尔曲线连接 source 和 target，宽度与流量成正比。这个例外验证了规则：当声明式库不覆盖某个图表类型时，降级到原生 SVG，但仍保持"纯 props 进、JSX 出"的组件契约。

**LoadDurationChart** (`<LineChart>`, stepAfter): 负荷持续曲线。数据按降序排列（最高负荷排第一个小时），`type="stepAfter"` 产生阶梯线。回答："多少小时的负荷超过峰值的 80%？"

**HeatmapChart** (HTML `<table>` 手写): 二维热力图。用 `<td>` 的 `backgroundColor` 编码数值——红高蓝低。这不是 Canvas 实现，而是纯 HTML/CSS，因为热力图的数据点数（zones x timesteps）远小于 Canvas 才值得的阈值。每个 `<td>` 有 `title` 属性作为悬停提示。

**PipeSizingTable** (HTML `<table>`, 非图表): 管径枚举结果表。五列：管段名称、管径 DN、设计流量 MW、利用率 %（>90% 黄色高亮）、年化成本。这不是可视化而是数据表——结构是典型的工程交付物格式。

### 2.3 通用封装模式

所有图表组件遵循三个模式：

1. **空数据保护**: 每个组件开头检查 `if (zoneIds.length === 0 || ...) return <p>无数据</p>`，防止 Recharts 在空数组上抛出内部错误。
2. **固定容器 + ResponsiveContainer**: `<div className="aspect-video"><ResponsiveContainer width="100%" height={300}>...</ResponsiveContainer></div>`——固定宽高比防止加载时的布局偏移（CLS），`ResponsiveContainer` 负责自适应宽度。
3. **数据转换在组件内**: 不要求调用方预处理数据。组件接收 `OptimizeResult` 子集，内部提取所需字段并 reshape 为 Recharts 需要的 `{ name, value }[]` 格式。

### 2.4 颜色方案

8 种热源的颜色在整个项目中使用统一的映射表（当前在组件内以 `COLORS` 数组形式重复定义；Sprint 4 将提取到 `lib/colors.ts` 作为共享常量）：

| 热源 | 颜色 | 语义 |
|---|---|---|
| coal_chp | #94a3b8 (灰) | 化石基荷 |
| gas_boiler | #ef4444 (红) | 化石调峰 |
| air_source_hp | #3b82f6 (蓝) | 电力驱动 |
| water_source_hp | #06b6d4 (青) | 水体热源 |
| solar_thermal | #f59e0b (黄) | 可再生间歇 |
| waste_heat | #10b981 (绿) | 工业余热 |
| biomass_boiler | #8b5cf6 (紫) | 可再生基荷 |
| electric_boiler | #ec4899 (粉) | 电力直热 |

这个颜色映射保证用户在 CapacityChart、DispatchChart、SankeyChart 之间切换时，同一种热源始终是同一颜色——视觉一致性是仪表盘可用性的前提。

---

## 3. Cytoscape.js——管网图编辑与可视化

### 3.1 库的选择

Cytoscape.js 是图论可视化库（学术领域标准——生物信息学中用于蛋白质相互作用网络的可视化，处理数百节点无压力）。ThermaNexus 选用它的理由：(a) 成熟——处理几十个节点和上百条边的 DH 网状管网绰绰有余；(b) 可扩展——自定义节点形状、边样式、CSS-like 样式表；(c) 内置交互——拖拽、选择、缩放/平移开箱即用；(d) 内置布局算法——`circle` (环形)、`cose` (力导向)、`grid` (网格)、`preset` (手工位置)。

### 3.2 NetworkEditor 组件实现

NetworkEditor (`frontend/components/network/NetworkEditor.tsx`) 将分区和管段渲染为交互式图：

```tsx
// 初始化：useRef 保存 Cytoscape 实例，不触发 React re-render
const containerRef = useRef<HTMLDivElement>(null);
const cyRef = useRef<Core | null>(null);

useEffect(() => {
  if (!containerRef.current) return;
  // 从 props 构建图元素列表
  const elements: cytoscape.ElementDefinition[] = [
    ...zones.map((z) => ({ data: { id: z.id, label: z.name }, classes: "zone" })),
    ...pipes.map((p, i) => ({
      data: { id: `pipe-${i}`, source: p.fromZone, target: p.toZone, label: `${p.lengthM}m` },
      classes: p.isExisting ? "pipe existing" : "pipe",
    })),
  ];
  const cy = cytoscape({
    container: containerRef.current,
    elements,
    style: [ /* CSS-like 样式规则 */ ],
    layout: { name: "circle" },
  });
  cyRef.current = cy;
  return () => { cy.destroy(); };  // 组件卸载清理
}, [zones, pipes]);
```

**核心设计决策**:

- **Cytoscape 实例放在 `useRef` 而非 `useState`**: Cytoscape 实例是一个有状态的对象（保存所有节点位置、缩放级别、选中状态），但它的内部变化不应触发 React 重新渲染。React 只负责初始化和销毁，中间的所有交互由 Cytoscape 内部管理。
- **`layout: { name: "circle" }`**: 默认使用圆形布局。Sprint 4 计划切换到 `cose`（力导向布局），使物理上相邻的分区在图上也相邻。
- **CSS-like 样式**: `selector: ".pipe.existing"` → `"line-color": "#64748b", width: 4`——已有管段用粗线+深色，候选管段用细线+浅色。这与浏览器的 CSS 选择器语法完全一致，降低学习成本。

**违例高亮模式** (`violationHighlight`): 当后端检测到水力违例（某管段 p > p_max），props 中的 `violationHighlight` 包含违例管段键（格式 `"zoneA→zoneB": true`）。NetworkEditor 响应式地将违例边染红：

```tsx
useEffect(() => {
  if (!cy || !violationHighlight) return;
  cy.edges().forEach((edge) => {
    const key = `${edge.source().id()}→${edge.target().id()}`;
    const altKey = `${edge.target().id()}→${edge.source().id()}`;
    const isViolating = violationHighlight[key] || violationHighlight[altKey];
    edge.style("line-color", isViolating ? "#ef4444" : "#94a3b8");
  });
}, [violationHighlight]);
```

**导出机制**: 按钮 `handleExport` → 遍历 `cy.edges()` → 从每条边的 `data()` 提取 `fromZone`, `toZone`, `lengthM`, `diameterMm`, `isExisting` → 构造 `PipeDef[]` → 调用 `onPipesChange(exported)`。用户在网络编辑器中的拓扑修改通过这个回调同步回 page state。

### 3.3 React 与命令式库的集成模式

Cytoscape.js 是命令式 API——它需要 `new Cytoscape({...})` 实例化，然后通过 `cy.add()`, `cy.edges()`, `cy.style()` 等命令操作。这与 React 的声明式范式存在根本张力。NetworkEditor 使用的解决模式是：

1. **`useRef` 桥接**: ref 是可变的容器（`.current`），不触发 re-render。Cytoscape 实例存入 ref，React 不"看到"Cytoscape 的内部状态。
2. **`useEffect` 初始化**: 在 effect 中创建 Cytoscape 实例，cleanup 函数中 `cy.destroy()`。
3. **Props 变化 → 命令式更新**: 当 `zones` 或 `pipes` props 变化时，`useEffect` 重新执行（先 destroy 旧实例，再创建新实例）。Sprint 4 计划优化为增量更新——通过 `cy.json()` 同步而非重建。
4. **事件 → 回调**: 用户操作（拖拽、点击）触发 Cytoscape 事件 → 事件处理器调用 React props 中的回调（如 `onPipesChange`）→ 回调更新 page state → React 重新渲染其他相关组件。

这个模式在命令式库和声明式框架之间建立了一个清晰的边界——Cytoscape 负责图内部的交互逻辑，React 负责将图状态传递给其他组件。

---

## 4. MapLibre GL JS——GIS 底图（Sprint 4）

### 4.1 库的选择

MapLibre GL JS 是 Mapbox GL JS v1 的 BSD-licensed fork——功能等同但无需 API key、无使用量限制。选用理由：(a) BSD license——无商业限制；(b) OpenStreetMap 瓦片——全球覆盖、免费；(c) 矢量瓦片——缩放时无像素化，客户端渲染；(d) WebGL 渲染——GPU 加速，百万级要素仍保持 60fps。

对比排除项：Google Maps（需 API key + 付费）、百度地图（需 key + 坐标偏移 GCJ-02 增加复杂度）、Leaflet（栅格瓦片，缩放体验不如矢量瓦片；不支持 GPU 渲染）。

### 4.2 GISMapView 组件设计

GISMapView 根据数据可用性分为三个渲染层级：

- **Tier A** (CABR 提供真实坐标): 完整 GeoJSON 叠加——分区多边形（`Polygon`）、管段线串（`LineString`）、热源点标记（`Point`）。地图坐标系统为 WGS84。
- **Tier B** (OSM 伪坐标): 分区形心放置在 OSM 城市中心，管段画为直线。视觉上"像地图"，但几何精度限于道路网络推断的长度。
- **Tier C** (无坐标): 回退到 Cytoscape.js NetworkEditor——零成本，零 GeoJSON。

条件渲染模式：

```tsx
{coordinates ? (
  <GISMapView zones={zones} pipes={pipes} coordinates={coordinates} />
) : (
  <NetworkEditor zones={zones} pipes={pipes} onPipesChange={handlePipesChange} />
)}
```

两个组件互斥渲染——同一个页面位置要么显示 GIS 地图，要么显示图编辑器，不会同时存在。

### 4.3 典型 MapLibre GL JS 模式

```tsx
// 初始化地图实例
const map = new maplibregl.Map({
  container: containerRef.current,
  style: "https://basemaps.cartocdn.com/gl/positron-gl-style/style.json",  // OSM 底图样式
  center: [116.4074, 39.9042],  // 北京中心经纬度
  zoom: 11,
});

map.on("load", () => {
  // 添加分区多边形图层
  map.addSource("zones", { type: "geojson", data: zonesGeoJSON });
  map.addLayer({ id: "zone-fill", type: "fill", source: "zones",
    paint: { "fill-color": "#3b82f6", "fill-opacity": 0.2 } });
  // 添加管段图层（线宽 = 管径映射）
  map.addSource("pipes", { type: "geojson", data: pipesGeoJSON });
  map.addLayer({ id: "pipe-lines", type: "line", source: "pipes",
    paint: { "line-width": ["/", ["get", "diameterMm"], 100],
             "line-color": ["get", "flowColor"] } });
  // 添加热源标记
  map.addSource("sources", { type: "geojson", data: sourcesGeoJSON });
  map.addLayer({ id: "source-markers", type: "circle", source: "sources",
    paint: { "circle-radius": 8, "circle-color": ["get", "techColor"] } });
});
```

**图层组织**: 底图瓦片（OSM） → 分区块（半透明填充，颜色按热密度） → 管段（线宽 = 管径，颜色按流向） → 热源标记（圆形，颜色按技术类型） → 建筑群点簇。后添加的图层渲染在上层。

**交互**: 点击分区 → 弹窗显示需求曲线；点击管段 → 弹窗显示流量时间序列；悬停建筑群 → 显示 1R1C 建筑参数。

### 4.4 与 Cytoscape.js 的互补关系

Cytoscape.js 擅长**拓扑编辑**（添加/删除/修改管段、移动节点）——图的可编辑性是其核心价值。MapLibre GL JS 擅长**空间上下文**（管段在地理空间中的实际走向、与道路/河流/建筑物的关系）——地理精度是其核心价值。一个场景规划工具需要两者：编辑拓扑时用 Cytoscape.js（看逻辑结构），查看结果时切换到 MapLibre（看地理布局）。两者通过 `pipes` + `coordinates` 共享数据，由 Page 根据坐标可用性决定渲染哪个。

---

## 5. WebGPU / Canvas 2D——管段流动画

### 5.1 视觉隐喻

FlowAnimation (`frontend/components/network/FlowAnimation.tsx`) 在管段路径上驱动粒子流动：

- **粒子速度** = 流量 / 截面积（高流量 → 快速移动，零流量 → 静止）
- **粒子方向** = 流向（正向绿色，反向红色）
- **粒子密度** = 流量大小（更高流量 → 更多粒子同时可见）
- **颜色温度**: 供水管段粒子为红色（高温），回水管段粒子为蓝色（低温）——Sprint 4 实现

### 5.2 Canvas 2D 实现（当前）

当前实现使用 Canvas 2D + `requestAnimationFrame` 循环：

```tsx
const canvasRef = useRef<HTMLCanvasElement>(null);
const stepRef = useRef(timestepIndex);  // 避免 timestepIndex 作为 effect 依赖导致重初始化
stepRef.current = timestepIndex;

useEffect(() => {
  const ctx = canvas.getContext("2d");
  // 计算节点位置（当前简化：圆形均匀分布）
  nodeIds.forEach((id, i) => {
    const angle = (2 * Math.PI * i) / nodeIds.length - Math.PI / 2;
    nodePos[id] = { x: cx + r * Math.cos(angle), y: cy + r * Math.sin(angle) };
  });

  const render = () => {
    const currentStep = stepRef.current;  // 读取最新 timestepIndex
    ctx.clearRect(0, 0, W, H);
    // 画节点 → 画管段边 → 画流动粒子
    for (const pipe of pipes) {
      const flowVal = flows[key]?.[currentStep] ?? 0;
      const nParticles = Math.min(Math.ceil(Math.abs(flowVal) / 20), 20);  // 粒子数 ∝ 流量
      for (let p = 0; p < nParticles; p++) {
        const t = ((phase / 100 + p / nParticles) % 1 + 1) % 1;  // 粒子沿管段位置 (0→1)
        ctx.arc(from.x + dx * t, from.y + dy * t, 3, 0, 2 * Math.PI);  // 半径 3px
        ctx.fillStyle = flowVal > 0 ? "#10b981" : "#ef4444";  // 正向绿、反向红
      }
    }
    if (playing) animFrameRef.current = requestAnimationFrame(render);
  };
  render();
  return () => { if (animFrameRef.current) cancelAnimationFrame(animFrameRef.current); };
}, [pipes, flows, playing]);  // timestepIndex 通过 stepRef.current 读取，不触发重初始化
```

关键设计：`timestepIndex` 变化时不应重新初始化整个 canvas 和节点位置——只应改变粒子速度。`stepRef` 模式允许 `render` 函数读取最新的 `timestepIndex` 而不将其列为 `useEffect` 依赖，从而避免每步都重建 canvas 上下文。

### 5.3 WebGPU 升级路径（Sprint 4）

WebGPU 是下一代 Web 图形 API（相当于浏览器端的 Vulkan/Metal/DirectX 12）。FlowAnimation 的 WebGPU 路径将粒子更新卸载到 GPU 计算着色器：

```
CPU (JS)                          GPU (Compute Shader)
  │                                  │
  ├─ 上传 flows[t] 到 uniform buffer │
  ├─ dispatch(particle_count / 64)   │
  │                                  ├─ 64 线程并行更新粒子位置
  │                                  │  pos[i] += direction[i] * speed[i] * dt
  │                                  │  if pos[i] > pipe_length: wrap to 0
  │                                  │
  ├─ 顶点着色器: 粒子位置 → 顶点   │
  ├─ 片元着色器: 粒子颜色           │
  └─ present()                       └─ 渲染到 canvas
```

WebGPU 路径的粒子数可达数千（vs Canvas 2D 的几十个），且帧率稳定在 60fps——因为每个粒子的物理计算在 GPU 上并行执行，64 个粒子用一个线程组同时处理。

**浏览器支持** (2026): Chrome 113+, Edge 113+, Firefox Nightly。Safari 正在开发中（WebKit 已合并 WebGPU 支持，预计 Safari 19 正式发布）。Canvas 2D fallback 覆盖所有浏览器。

**功能检测**:
```typescript
const hasWebGPU = typeof navigator !== "undefined" && "gpu" in navigator;
const useGPU = hasWebGPU && (await navigator.gpu!.requestAdapter()) !== null;
```

---

## 6. ONNX Runtime Web——浏览器端神经网络推理

### 6.1 不是可视化，但是可视化的使能器

ONNX Runtime Web (`onnxruntime-web` v1.26, `frontend/lib/onnx.ts`) 在浏览器中运行预训练的 ONNX 神经网络模型。它在可视化体系中的角色：MPC 演示模式下，浏览器本地运行负荷预测和策略网络，生成调度数据，驱动 FlowAnimation 的粒子动画——全程不依赖后端。

### 6.2 双模型架构

```typescript
import * as ort from "onnxruntime-web";

// 模型 1: 负荷预测 (TFT / LSTM)
export async function loadForecastModel(modelPath: string): Promise<ort.InferenceSession> {
  return await ort.InferenceSession.create(modelPath, {
    executionProviders: ["webgpu", "wasm"],  // 优先 GPU，fallback CPU
  });
}

// 输入: [1, 72, 8] — encoder (72h 历史窗口 × 8 特征)
//       [1, 48, 8] — decoder (48h 天气预报 + 时间特征)
// 输出: [48] — 热需求预测
export async function inferForecast(
  session: ort.InferenceSession,
  encoderInput: Float32Array,
  decoderInput: Float32Array,
): Promise<Float32Array> {
  const enc = new ort.Tensor("float32", encoderInput, [1, 72, 8]);
  const dec = new ort.Tensor("float32", decoderInput, [1, 48, 8]);
  const outputs = await session.run({ x_enc: enc, x_dec: dec });
  return outputs.heat_demand.data as Float32Array;
}

// 模型 2: MPC 策略网络 (ResMLP)
export async function loadPolicyModel(modelPath: string): Promise<ort.InferenceSession> { ... }

// 输入: [1, state_dim] — 系统状态向量 (~80 维)
// 输出: [action_dim] — 调度动作 (~30 维)
export async function inferPolicy(
  session: ort.InferenceSession,
  state: Float32Array,
): Promise<Float32Array> {
  const input = new ort.Tensor("float32", state, [1, state.length]);
  const outputs = await session.run({ input });
  return outputs.action.data as Float32Array;
}
```

### 6.3 执行提供器

ONNX Runtime Web 支持两个执行提供器（execution provider），按优先级顺序尝试：

1. **WebGPU** (`"webgpu"`): GPU 加速推理。TFT 注意力层和 ResMLP 矩阵乘法在 GPU 上执行。推理延迟 <1ms（模型小，Warm-up 后）。需要浏览器支持 WebGPU。
2. **WASM** (`"wasm"`): CPU 推理——编译为 WebAssembly 的 ONNX Runtime 内核。所有浏览器通用。推理延迟 ~10ms。

配置中的顺序 `["webgpu", "wasm"]` 表示优先尝试 WebGPU，不可用时自动降级到 WASM。前端代码无需处理降级逻辑——ONNX Runtime 在 `InferenceSession.create()` 时自动选择。

### 6.4 MPC 演示模式数据流

```
1. 用户打开 /mpc 页面，选择 "NN 模式"
2. 页面加载 ONNX 模型（首次 ~15MB 下载，浏览器缓存后续访问）
3. 页面加载历史天气数据 + 天气预报（来自后端或静态 JSON）
4. 每步 (6h 间隔):
   a. inferForecast(historical_72h, forecast_48h) → heat_demand[48]
   b. inferPolicy(state_vector) → dispatch_action[30]
   c. 将 dispatch_action 传给 FlowAnimation → 粒子速度/密度更新
   d. thermasim API（后端）执行仿真 substep → 返回新 state_vector
   e. state_vector 更新 → 下一轮 policy 推理
5. 整个过程在浏览器端闭环——后端只提供天气数据 + 仿真状态更新
```

**模型大小**: TFT (load forecast) ~12.5MB fp16, ResMLP (policy) ~2.6MB fp16。首次加载时用户感知延迟约 2-3 秒（取决于网络），后续由浏览器缓存。

**Fallback**: 如果 ONNX 模型加载失败或推理出错，页面回退到"LP 模式"——直接调用后端 LP 求解器生成调度数据，动画由 LP 结果驱动。NN 加速是可选的，LP 是永远可用的 fallback。

---

## 7. 跨组件视觉一致性

### 7.1 颜色规范

前文所述的 8 种热源颜色映射应在整个前端保持一致。当前实现中颜色数组在多个图表组件中重复定义（`COLORS = ["#3b82f6", "#ef4444", ...]`）。Sprint 4 计划将其提取到 `lib/colors.ts`：

```typescript
// lib/colors.ts (planned)
export const SOURCE_COLORS: Record<string, string> = {
  coal_chp:         "#94a3b8",
  gas_boiler:       "#ef4444",
  air_source_hp:    "#3b82f6",
  water_source_hp:  "#06b6d4",
  solar_thermal:    "#f59e0b",
  waste_heat:       "#10b981",
  biomass_boiler:   "#8b5cf6",
  electric_boiler:  "#ec4899",
};
export const CARBON_COLOR = "#374151";      // 深灰
export const STORAGE_SOC_GRADIENT = ["#10b981", "#f59e0b", "#ef4444"];  // 绿→黄→红
```

所有图表组件从 `lib/colors.ts` import，修改颜色只需改一个文件。

### 7.2 排版与响应式

- **字体**: Tailwind CSS 默认 system font stack（macOS: SF Pro / PingFang SC, Windows: Segoe UI / Microsoft YaHei）。中文通过 `@import url('https://fonts.googleapis.com/css2?family=Noto+Sans+SC&display=swap')` 引入——Sprint 4。
- **响应式断点**: Tailwind `sm` (640px), `md` (768px), `lg` (1024px), `xl` (1280px)。仪表盘网格：移动端 1 列 → 平板 2 列 → 桌面 3 列。
- **Chart tooltips**: Recharts 默认 tooltip 显示精确值。自定义 formatter 四舍五入到 1 位小数并附加单位（MW, 万元, tCO2）。
- **加载状态**: 每个图表容器有固定尺寸（`aspect-video` 或显式 height），防止数据加载前后布局偏移（CLS）。使用 Tailwind `animate-pulse` 产生骨架屏闪烁效果。

### 7.3 空数据与边界情况

所有 10 个图表/表格组件统一处理空数据：开头检查必需数据是否为空 → 返回 `<p className="text-sm text-gray-400">无数据</p>`（或等效占位文本）。这确保 (a) 后端返回空结果时前端不崩溃，(b) 图表区始终有固定高度的占位符维持布局稳定。

---

## 8. 习题

**(a) Recharts 分组柱状图**

给定分区装机容量数据 `capacities: Record<string, Record<string, number>>`——第一层键为热源 ID（`"coal_chp"`, `"air_source_hp"` 等），第二层键为分区 ID（`"zone_a"`, `"zone_b"` 等），值为装机容量 (MW)。写出 CapacityChart 中数据转换部分的代码：将原始数据 reshape 为 Recharts `<BarChart>` 的 `data` prop 格式。要求每个分区一组柱，同一分区内的多条柱按热源区分颜色。

**(b) 流向反转的粒子动画**

一条管段在 timestep 10 的流量为 50 MW（从 zone_a 流向 zone_b），在 timestep 11 反转为 -30 MW（从 zone_b 流向 zone_a）。分析 FlowAnimation 应如何响应这个变化：

- 粒子方向如何变化？（提示：`flowVal > 0` 的分支逻辑）
- 粒子速度的大小是否变化？如果是，应该如何变化？
- 颜色应如何变化？（正向 = 绿，反向 = 红）
- 如果播放暂停在 timestep 10.5（过渡中间），粒子应处于什么状态？

**(c) Cytoscape.js vs MapLibre GL JS 的互补性**

比较 Cytoscape.js 和 MapLibre GL JS 在展示 DH 管网时的优劣。对每种库，描述一个它显著优于另一个的使用场景。为什么项目同时使用两者，而不是只用一个？

**(d) WebGPU 功能检测与降级策略**

WebGPU 可能在部分浏览器（如旧版 Safari）中不可用。设计一个功能检测策略：

- 检测 WebGPU 可用性需要检查什么 API？
- 如果 WebGPU 不可用，应降级到什么渲染路径？
- 在 WebGPU → Canvas 2D 降级中，哪些视觉特性需要削弱（如粒子数量、帧率）？
- ONNX Runtime Web 的 WebGPU → WASM 降级是 ONNX Runtime 自动处理的还是需要开发者显式处理？

---

> **本文承诺**: 读完本文后，你应当能够：(1) 理解四个可视化库各自的适用领域和选择理由；(2) 阅读并修改 9 个图表组件——理解数据转换模式、颜色方案和响应式封装；(3) 理解 Cytoscape.js 如何在 React 中通过 `useRef` + `useEffect` 模式集成；(4) 理解 MapLibre GL JS 的 GeoJSON 图层叠加模式和与 NetworkEditor 的互补关系；(5) 理解 FlowAnimation 的 Canvas 2D 实现及 WebGPU 升级路径；(6) 理解 ONNX Runtime Web 在浏览器中运行 NN 推理的数据流和降级策略；(7) 跟踪视觉一致性（颜色、排版、响应式、加载状态）在各组件间的实现方式。
