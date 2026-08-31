# P15 前端组件架构与数据流

> 面向：全体 · 前置：P14（Next.js/TypeScript 基础）· 参考：[架构文档 §6](../../docs/design/architecture-overall.md)
> 目标：理解 ThermaNexus 前端的组件组合模式、页面级状态管理、横切 `lib/` 模块设计以及这些架构选择的理由。

---

## 1. 组件树与单向数据流

ThermaNexus 前端的架构可以用一句话概括：**所有状态向上提升，所有数据向下流动**。这是 React 社区"lifting state up"原则的系统性应用，但在本项目中上升为硬性架构约束。

### 1.1 组件树层级

```
Page (owns all state, calls lib/api.ts)
  +-- NetworkEditor       ← props: { zones, pipes, onPipesChange, violationHighlight? }
  +-- GISMapView          ← props: { zones, pipes, coordinates }        (Sprint 4)
  +-- FlowAnimation       ← props: { pipes, flows, timestepIndex, playing }
  +-- CapacityChart       ← props: { capacities, zoneIds, sourceIds }
  +-- DispatchChart       ← props: { dispatch, zoneIds, sourceIds, timestepLabels }
  +-- CostChart           ← props: { costBreakdown }
  +-- EmissionChart       ← props: { scenarios[] }
  +-- StorageChart        ← props: { storageSoc, storageIds, zoneIds, timestepLabels }
  +-- ParetoChart         ← props: { points[], onPointClick? }
  +-- SankeyChart         ← props: { flows[] }
  +-- LoadDurationChart   ← props: { demand[][], zoneIds }
  +-- HeatmapChart        ← props: { demand[][], zoneIds, timestepLabels }
  +-- MPCDashboard        ← props: { timesteps[], currentStep, zoneIds, sourceIds, storageIds }
  |     +-- MPCSlider     ← props: { playing, speed, currentStep, totalSteps, callbacks }
  +-- LLMChat             ← props: { scenarioId }
```

这张树图不是示意图——它是 `frontend/CLAUDE.md` 中写入的实现规范。每一条箭头都是一个 `(props) => JSX` 契约。

### 1.2 单向数据流规则

数据在系统中只沿一个方向流动，不允许回路：

1. **Page 调用 `lib/api.ts`** —— 发出 HTTP 请求，获取优化结果、场景列表或 MPC 日志。`lib/api.ts` 只连接唯一后端 orchestration（:8002）：`/api/*` 经 next.config rewrite 代理，重端点（如 pareto）经 `NEXT_PUBLIC_API_URL` 直连。Page 层不感知这个细节——它只调用类型安全的函数签名如 `runOptimize()`、`runMPC()`。
2. **Page 将返回数据存入 `useState`** —— 页面是唯一持有业务数据的组件。
3. **Page 将数据切片后以 props 传给子组件** —— 每个子组件只接收它需要的字段，不接收整个 state 对象。
4. **子组件渲染 JSX，不发起 API 调用** —— 组件的职责终结于将 props 转换为 DOM。
5. **用户交互通过回调向上传递** —— 子组件调用 `onPipesChange`、`onPointClick` 等回调，Page 处理状态变更，触发子组件重新渲染。

### 1.3 为什么禁止组件直接 fetch

如果每个图表独立调用 API，会产生三个具体问题：

- **重复请求**。`CapacityChart` 和 `SankeyChart` 需要同一份 `capacities` 数据——如果各自 fetch，会对 `/optimize` 端点发出两次请求，浪费计算资源（每次 LP 求解 30-120 秒）。
- **数据不一致**。两次请求之间 solver 状态可能变化，导致两个图表展示不同优化结果的数据。
- **竞态条件**。组件卸载时未完成的请求可能更新已销毁的组件状态，触发 React 内存泄漏警告。

将数据获取集中到 Page 层解决了这三个问题：一次请求，一份数据，多次分发。

### 1.4 一个典型实例：管网编辑联动

这是单向数据流最清晰的示范。Page 的 state 中持有 `pipes: PipeDef[]`。当用户在 `NetworkEditor` 中拖动节点或添加管段后：

```
User drags node in NetworkEditor
  → NetworkEditor calls onPipesChange(updatedPipes)
  → Page's setPipes(updatedPipes) re-renders Page
  → FlowAnimation receives new pipes as props → re-renders with new geometry
  → SankeyChart receives updated capacity allocation → re-renders
```

两个组件——`NetworkEditor` 和 `FlowAnimation`——从不直接通信。它们不知道彼此的存在。这种解耦意味着可以用 `GISMapView` 替换 `NetworkEditor`（当场景包含坐标数据时），`FlowAnimation` 完全不受影响。

---

## 2. 页面级状态管理

### 2.1 无全局状态管理器

ThermaNexus 前端不使用 Redux、Zustand、MobX 或 React Context 来管理业务数据。每个页面通过 `useState` 自管理状态。原因：

- **页面之间不共享业务数据**。Dashboard 页的 `OptimizeResult` 与 Scenario 页的 `Scenario` 对象没有重叠——用户不可能同时查看两个不同场景的优化结果。
- **页面切换时数据天然过期**。从 Dashboard 切换到 MPC 页面时，前者的 solver 输出对后者无意义。
- **零样板代码**。6 个页面 × 各自 3-4 个 state 变量 vs 一个全局 store 需要 action/reducer/selector 三层间接引用——前者简单且类型安全。

唯一的全局状态存在于 `layout.tsx` 中的 UI 层面：导航标签的选中状态、LLM 抽屉的开关状态。这些是与任何业务数据无关的纯 UI 状态。

### 2.2 Dashboard 页面状态示例

`app/dashboard/page.tsx` 的状态结构是该模式的标准范例：

```typescript
type PageState =
  | { phase: "idle" }
  | { phase: "loading" }
  | { phase: "result"; result: OptimizeResult }
  | { phase: "error"; message: string };

const [state, setState] = useState<PageState>({ phase: "idle" });
const [selectedId, setSelectedId] = useState("");
const [paretoData, setParetoData] = useState<ParetoResult | null>(null);
const [selectedParetoIndex, setSelectedParetoIndex] = useState(0);
```

这里使用了 TypeScript 的**可辨识联合类型**（discriminated union）——`phase` 字段作为标签，使得 TypeScript 能够在每个分支中精确推断 `state` 的类型。在 `phase === "result"` 分支中，`state.result` 的类型被自动收窄为 `OptimizeResult`，无需手动类型断言。

### 2.3 三态渲染模式

每个页面强制执行加载中 / 错误 / 数据三态处理：

```typescript
if (state.phase === "loading") {
  return <ChartSkeleton />;  // 骨架屏，带 animate-pulse 动画
}

if (state.phase === "error") {
  return (
    <div className="error">
      <p>{state.message}</p>
      <button onClick={() => setState({ phase: "idle" })}>返回重试</button>
    </div>
  );
}

// state.phase === "result" — 正常渲染
```

骨架屏使用 Tailwind 的 `animate-pulse` 类，在数据加载期间提供视觉反馈，防止 Layout Shift——图表区域的高度在加载前后保持一致。错误状态下提供"返回重试"按钮，将页面重置为 `idle` 阶段，用户可重新输入场景 ID 后再次加载。

### 2.4 CMV：Coordinated Multiple Views

Dashboard 页面的 9 个图表实现了经典的 CMV（多视图联动）模式，但使用的是 React 原生机制，无需专门的可视化联动库。

用户点击 Pareto 前沿上的一个点：

```typescript
// ParetoChart.tsx
<Scatter
  data={data}
  fill="#3b82f6"
  onClick={(entry) => {
    if (onPointClick && payload.index != null) onPointClick(payload.index);
  }}
/>
```

回调链：`ParetoChart.onPointClick(i)` → `DashboardPage.setSelectedParetoIndex(i + 1)` → React 重新渲染 DashboardPage → 所有 9 个图表组件收到更新后的 props（`activeCapacities` 切换为 Pareto 点的容量配置）→ 全部重新渲染。这里没有事件总线、没有 Redux dispatch、没有自定义 hook——只是 React 的 `useState` 触发重新渲染。

关键设计点：`selectedParetoIndex = 0` 表示基准方案（`OptimizeResult`），`1..n` 对应 `ParetoPoint[]`。`activeCapacities` 根据此索引动态选择数据源：

```typescript
const activeCapacities = activeParetoPoint?.capacities ?? result.capacities;
```

---

## 3. 图表组件设计模式

### 3.1 9 个图表，零个基类

`frontend/components/charts/` 目录包含 9 个图表组件和一个 `PipeSizingTable`。每个图表是一个独立的函数组件，**只共享 TypeScript 接口，不共享基类**。

这一规则源自 React 社区从类组件向函数组件的演变经验：chart 组件之间的共性不在于渲染逻辑（条形图与 Sankey 图的 SVG 结构完全不同），而在于它们消费的数据来自同一个 `OptimizeResult`。用继承表达这种关系会导致脆弱的基类层次——当第 10 个图表需要 `OptimizeResult` 中一个基类未覆盖的字段时，要么修改基类（影响所有子类），要么绕过基类（违背继承的初衷）。

不共享基类意味着每个图表有自己的文件、自己的 props 接口、自己的空数据守卫。它们彼此独立，可以被并行开发和测试。

### 3.2 统一模式

所有图表组件遵循一致的模板：

```typescript
"use client";

import { ... } from "recharts";
import type { CapacityChartProps } from "@/types/scenario";

export function CapacityChart({ capacities, zoneIds, sourceIds }: CapacityChartProps) {
    // 1. 空数据守卫
    if (zoneIds.length === 0 || sourceIds.length === 0) {
        return <p className="text-sm text-gray-400">无数据</p>;
    }

    // 2. 数据转换（props → Recharts 格式）
    const data = zoneIds.map((zone) => {
        const row: Record<string, number | string> = { zone };
        for (const src of sourceIds) {
            row[src] = capacities[src]?.[zone] ?? 0;
        }
        return row;
    });

    // 3. 声明式渲染
    return (
        <ResponsiveContainer width="100%" height={300}>
            <BarChart data={data}>
                <CartesianGrid strokeDasharray="3 3" />
                <XAxis dataKey="zone" />
                <YAxis />
                <Tooltip />
                <Legend />
                {sourceIds.map((src, i) => (
                    <Bar key={src} dataKey={src} fill={COLORS[i % COLORS.length]} />
                ))}
            </BarChart>
        </ResponsiveContainer>
    );
}
```

这个模板的四个部分：

1. **空数据守卫**在最顶部——如果数据为空，返回一个灰色提示文本，不渲染图表容器。这避免了 Recharts 在空数据时抛出内部错误。
2. **数据转换**将 `OptimizeResult` 的字段结构（`Record<string, Record<string, number>>`）转换为 Recharts 期望的数组格式（`Array<Record<string, number | string>>`）。这些转换是纯函数，不修改 props。
3. **`ResponsiveContainer`** 包裹每个图表，使其随父容器宽度自适应。固定 `height={300}` 保证一致的视觉比例。
4. **声明式 Recharts JSX**——`<BarChart>`、`<Bar>`、`<XAxis>` 等元素直接映射到 SVG 结构，无需命令式 DOM 操作。

### 3.3 CLS 预防

所有图表容器使用 Tailwind `aspect-video` 或固定高度（300px），配合 `ResponsiveContainer width="100%"`。图表在数据加载前占据相同的空间——骨架屏的 `h-48` 与实际渲染高度一致——避免了 Cumulative Layout Shift（页面加载时元素跳动），这在竞赛演示场景中直接影响评审体验。

### 3.4 ParetoChart 唯一交互

ParetoChart 是 9 个图表中唯一包含交互的——它接收可选的 `onPointClick` 回调，点击散点时触发。其他 8 个图表是纯展示组件，不包含交互逻辑。这不是因为其他图表不应该交互——而是当前阶段交互需求只出现在 Pareto 散点图上。当需要为 `DispatchChart` 添加时间范围选择时，只需在其 props 接口中增加 `onTimeRangeChange` 回调——不影响其他 8 个组件。

---

## 4. NetworkEditor -- Cytoscape.js 管网编辑

### 4.1 实现概览

`NetworkEditor`（`frontend/components/network/NetworkEditor.tsx`）使用 Cytoscape.js 实现交互式管网拓扑编辑。它接收 4 个 props：

```typescript
interface NetworkEditorProps {
    zones: Array<{ id: string; name: string; lat?: number; lon?: number }>;
    pipes: PipeDef[];
    onPipesChange: (pipes: PipeDef[]) => void;
    violationHighlight?: Record<string, boolean>;  // {`from→to`: isViolating}
}
```

组件内部使用 `useRef` 持有 Cytoscape 实例引用，避免了 React 状态与 Cytoscape 内部状态的冲突——Cytoscape.js 是一个命令式库，有自己的状态管理，不应与 React 的虚拟 DOM 状态混合。

### 4.2 生命周期

1. **初始化**（`useEffect`，依赖 `[zones, pipes]`）：将 zones 渲染为圆形节点，pipes 渲染为 bezier 曲线边。既有管段（`isExisting: true`）以更粗的灰色线条区分于新建管段。
2. **违规高亮**（独立 `useEffect`，依赖 `[violationHighlight]`）：当后端水力可行性检查失败时，`violationHighlight` 携带每条管段的违规布尔值。违规管段的边颜色切换为红色（`#ef4444`）。收敛后所有边恢复灰色。
3. **导出**（`onPipesChange` 回调）：用户点击"导出管段"按钮时，将所有边序列化为 `PipeDef[]` 并向上传递给 Page。

### 4.3 GISMapView 条件替换

当场景包含地理坐标数据（`zones` 中 `lat` 和 `lon` 字段非空）时，Page 渲染 `GISMapView`（基于 MapLibre GL JS，使用 BSD 许可的开源瓦片，无需 API Key）替代 `NetworkEditor`。两个组件共享相同的 props 接口子集（`zones` 和 `pipes`），Page 中的条件渲染是：

```typescript
{hasCoordinates ? (
    <GISMapView zones={zones} pipes={pipes} coordinates={coordinates} />
) : (
    <NetworkEditor zones={zones} pipes={pipes} onPipesChange={setPipes} />
)}
```

这种可替换性之所以成立，正是因为两个组件都遵循"props 输入，JSX/Cytoscape/MapLibre 输出，不持有业务状态"的契约。

---

## 5. FlowAnimation -- Canvas 管段流动画

### 5.1 职责与 Props

`FlowAnimation`（`frontend/components/network/FlowAnimation.tsx`）以 Canvas 2D 渲染管段中的动画粒子，直观展示热流方向与大小。

```typescript
interface FlowAnimationProps {
    pipes: Array<{ fromZone: string; toZone: string }>;
    flows: Record<string, number[]>;  // {`from→to`: [flow_t0, flow_t1, ...]}
    timestepIndex: number;
    playing: boolean;
}
```

- `flows` 是一个嵌套字典：键为 `"zoneA→zoneB"` 格式的管段标识，值为该管段各时间步的流量数组（MW）。正值为正向流，负值为反向流。
- `timestepIndex` 控制当前显示的时间步——由 `MPCSlider` 或自动播放驱动。
- `playing` 控制粒子动画是否运行。

### 5.2 渲染机制

组件使用 `requestAnimationFrame` 驱动 60fps 动画循环。每帧：

1. 清空 Canvas。
2. 绘制节点（圆形 + 标签）。
3. 绘制管段边线。
4. 对每条管段，根据当前时间步的流量值决定粒子数量（`min(ceil(|flow| / 20), 20)`）和颜色（正向绿色 `#10b981`，反向红色 `#ef4444`）。
5. 粒子沿管段方向均匀分布，`phase` 变量持续递增产生流动动画效果。

### 5.3 与 NetworkEditor 的通信

两者**从不直接引用对方**。通信完全通过 Page state 中转。当用户在 `NetworkEditor` 中删除一条管段后：

1. `NetworkEditor` 调用 `onPipesChange(updatedPipes)`。
2. Page 更新 `pipes` state。
3. `FlowAnimation` 收到新的 `pipes` props——其中不包含被删除的管段。
4. 下一帧渲染时，Canvas 中不再出现该管段的边线和粒子。

### 5.4 WebGPU 升级路径

当前实现使用 Canvas 2D API。Sprint 4 计划引入 WebGPU 后端用于粒子渲染，Canvas 2D 保留为 fallback（当浏览器不支持 WebGPU 时自动降级）。组件的外部接口（props）不因渲染后端变更而改变——这是"封装变化"的典型应用。

---

## 6. LLM 协驾架构

### 6.1 系统概览

LLM 协驾系统允许用户通过自然语言对话修改场景参数、触发优化、解读结果。系统由三个前端模块和一个后端代理组成。

LLM API credentials 存储在后端 `docker-compose.yml` 环境变量中，不暴露到浏览器。前端通过 `POST /llm/chat` 与后端代理通信，后端转发请求至外部 LLM API。

### 6.2 两个模块分工

`lib/llm.ts`（`frontend/lib/llm.ts`，约 22 行）实现 function calling 循环：

```
User sends message
  → POST /llm/chat (backend proxies to LLM)
  → LLM responds with tool_call or text
  → If tool_call: lib/scenario-tools.ts executes tool locally
  → Tool result sent back to LLM
  → LLM responds with natural language
  → Repeat until LLM responds with text only
```

`lib/scenario-tools.ts`（`frontend/lib/scenario-tools.ts`，约 23 行）定义 12 个工具：

| 工具 | 功能 | 参数 |
|------|------|------|
| `addSource` | 添加热源 | sourceType, capacityMw, zoneId |
| `removeSource` | 移除热源 | sourceType, zoneId |
| `modifyCapacity` | 修改热源容量 | sourceType, zoneId, capacityMw |
| `modifyStorage` | 修改储热参数 | storageType, zoneId, capacityMwh |
| `modifyPipe` | 修改管段参数 | fromZone, toZone, diameterMm |
| `modifyEconomicParam` | 修改经济参数 | paramName, value |
| `modifyComfort` | 修改舒适度设定 | tMin, tMax |
| `runOptimize` | 触发优化计算 | scenarioId |
| `compareResults` | 对比两次结果 | scenarioId1, scenarioId2 |
| `explainResult` | 解释优化结果 | scenarioId |
| `diagnoseInfeasibility` | 诊断不可行性 | scenarioId |
| `suggestImprovement` | 建议改进方案 | scenarioId |

每个工具包含：name、description、JSON Schema parameters。当前为 Tier 1（stub），Sprint 4 计划增加 Zod 校验的 executor 函数和 5 个读工具。

### 6.3 为什么 tool_call 在浏览器端执行

工具操作——如 `modifyCapacity` 修改本地场景对象、`runOptimize` 触发后端计算——在浏览器端执行而非后端。原因是：

- **操作的是前端状态**。场景 JSON 存在于浏览器内存中（用户正在编辑的场景），修改它不需要服务器参与。
- **LLM 不应直接访问 solver**。如果 `runOptimize` 在后端由 LLM 直接触发，LLM 可以无限制地发起 LP 求解——每次 30-120 秒消耗计算资源。在前端执行意味着用户看到每次工具调用，隐含了人工审批。
- **安全隔离**。后端代理只知道它在转发聊天消息——它不理解 tool_call 的语义。即使 LLM 产生恶意 tool_call，损害范围仅限于用户当前浏览器会话中的场景状态，不影响服务器。

### 6.4 持久化策略

LLM 对话持久化包含三个同步组件（存储在 localStorage 或 IndexedDB）：

- `messages[]` —— 完整对话历史。
- `scenario snapshot` —— 对话开始时的场景 JSON 快照。
- `tool_call_log[]` —— 已执行工具调用的完整记录。

对话恢复时三者同时加载——确保 LLM 上下文与场景状态一致。如果只恢复了 `messages[]` 而未恢复 `scenario snapshot`，LLM 会基于错误的场景状态继续推理。

---

## 7. lib/onnx.ts -- 浏览器端 ONNX 推理

### 7.1 动机

MPC 回放需要高频推理（48h 窗口，1h 步长，共 48 次推理）。如果在后端串行执行，每次需 HTTP 往返（~20ms 网络延迟 + ~0.5s LP 求解），48 步总计约 25 秒——演示体验差。将 ONNX 模型加载到浏览器端后，推理延迟降至 ~15ms（WebGPU）或 ~50ms（WASM），48 步回放可在 1 秒内完成。

### 7.2 模型与接口

两个 ONNX 模型：

- `load_forecast.onnx` —— LSTM 编码器-解码器，输入过去 72h 特征（[1, 72, 8] tensor），输出未来 48h 热负荷预测（[48]）。
- `mpc_policy.onnx` —— ResMLP 策略网络，输入状态向量（[1, ~80]），输出调度动作（[30]）。

接口模式：

```typescript
export async function loadForecastModel(path: string): Promise<ort.InferenceSession> {
    return await ort.InferenceSession.create(path, {
        executionProviders: ["webgpu", "wasm"],
    });
}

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
```

### 7.3 执行提供器优先级

`executionProviders: ["webgpu", "wasm"]` 实现了自动降级：

- **WebGPU**：GPU 加速推理，~1-15ms per inference。Chrome 113+、Edge 113+ 默认启用。
- **WASM**：CPU 推理，~30-50ms per inference。Safari、Firefox 及旧版 Chrome 的 fallback。

这种降级对调用方透明——`InferenceSession.create()` 自动选择可用的第一个提供器。MPC 页面不需要知道实际使用的是哪个后端。

### 7.4 与后端 LP 的关系

ONNX 推理结果不直接用于控制决策——它们通过 projection LP（~100 变量，< 5ms）投影到物理可行域。LP 始终是真理源（ground truth），NN 是加速近似。这一关系在前端也有体现：`runMPC(mode: "nn")` 比 `runMPC(mode: "lp")` 快 30 倍，但如果浏览器不支持 WebGPU 导致 NN 推理失败，MPC 页面回退到 LP 模式（通过 `runMPC` 请求后端逐步求解）。

---

## 8. 在项目文件中的位置

### 8.1 目录映射

```
frontend/
  app/
    layout.tsx                ← 根 layout + TabNav + LLMDrawer
    page.tsx                  ← 首页（导航 hub）
    scenario/page.tsx         ← 场景管理（CRUD）
    optimize/page.tsx         ← 优化计算（触发 + 进度）
    dashboard/page.tsx        ← 结果仪表盘（9 图表 + CMV）
    mpc/page.tsx              ← MPC 演示（3 面板 + 回放）

  components/
    charts/
      CapacityChart.tsx       ← 装机容量（条形图）
      DispatchChart.tsx       ← 调度出力（堆叠面积图）
      CostChart.tsx           ← 成本构成（饼图）
      EmissionChart.tsx       ← 排放对比（条形图）
      StorageChart.tsx        ← 储热状态（折线图）
      ParetoChart.tsx         ← Pareto 前沿（散点图）
      SankeyChart.tsx         ← 能流图（自定义 SVG）
      LoadDurationChart.tsx   ← 负荷持续曲线（排序折线）
      HeatmapChart.tsx        ← 源荷匹配热力图（2D 矩阵）
      PipeSizingTable.tsx     ← 管径选型表
      index.ts                ← barrel export

    network/
      NetworkEditor.tsx       ← Cytoscape.js 管网编辑
      FlowAnimation.tsx       ← Canvas/WebGPU 流动画

    mpc/
      MPCDashboard.tsx        ← MPC 指标面板
      MPCSlider.tsx           ← 回放控制滑块

    llm/
      LLMChat.tsx             ← 对话消息列表 + 输入框
      ToolCallCard.tsx        ← 工具调用结果卡片

  lib/
    api.ts                    ← 唯一 HTTP 客户端（~187 行）
    onnx.ts                   ← ONNX Runtime Web 封装（~63 行）
    llm.ts                    ← LLM function calling 循环（Sprint 4）
    scenario-tools.ts         ← 12 tool definitions（Sprint 4）

  types/
    scenario.ts               ← TypeScript 类型契约（~411 行）
```

### 8.2 架构文档参照

- 组件树与数据流 --> 架构文档 §6.1
- 页面路由与三态 --> 架构文档 §6.2
- 类型契约同步规则 --> 架构文档 §6.3
- LLM 协驾架构 --> 架构文档 §6.4
- 跨栈契约（`snake_case` / `camelCase`） --> 架构文档 §6.3
- 组件间通信规则 --> `frontend/CLAUDE.md`

---

## 9. 习题

**(a)** 描述用户点击 ParetoChart 上一个散点时的完整数据流：哪个组件更新了什么状态，哪些组件随后重新渲染？

**(b)** 一位开发者想新增一个展示储热效率随时间变化的图表。需要创建或修改哪些文件？写出该组件的 props 接口。

**(c)** 为什么 `lib/api.ts` 要作为唯一的 HTTP 入口点？列出若组件直接调用 `fetch()` 会产生的三个具体问题。

**(d)** LLM 协驾的 tool_call 在浏览器端本地执行（而非后端）。解释这样设计的架构原因。

---

> 版本 1.0 · 2026-07-01 · 面向 ThermaNexus 前端 Sprint 2-3 完成后的架构理解
