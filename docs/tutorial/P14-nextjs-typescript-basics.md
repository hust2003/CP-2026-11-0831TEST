# P14: Next.js + TypeScript 基础

**受众**: 全体——面向 Python 开发者，零 Web 开发经验
**关联包**: `frontend/`
**前置**: P8 开发工具链
**字数**: ~4000 中文

---

## 1. 为什么需要学前端

挑战杯"揭榜挂帅"赛题明确要求交付一个"数字化规划工具"——浏览器可访问、可交互。后端 (orchestration，进程内组合 thermanexus + thermasim) 完成所有计算，前端只负责展示与交互。核心原则：**所有重计算在服务端完成，浏览器是瘦客户端**。

前端不是"产品"，它是产品的接口。但没有它，求解器只是一个命令行工具，评委无法探索、对比、回放。ThermaNexus 的前端提供了 5 个页面——场景管理、优化计算、结果仪表盘（9 张交互图表）、MPC 闭环仿真回放，以及首页导航——所有这些都通过 HTTP 调用后端，后端返回 JSON，前端渲染为图表和表单。

本教程以 Python 开发者的视角介绍 Next.js + TypeScript，目标是让你能读懂并修改 `frontend/` 目录下的代码。我们不教如何从零搭建项目——只教理解这个项目的前端架构所需的语言和框架概念。

---

## 2. TypeScript 快速入门（面向 Python 开发者）

TypeScript 是 JavaScript 的超集：合法的 JavaScript 就是合法的 TypeScript，但 TypeScript 增加了**静态类型系统**。用 Python 类比：TypeScript = JavaScript + 一个内置的 `mypy`，类型注解是语言一等公民，写在代码中而不是外部 stub 文件。

### 2.1 基础语法对照

| 概念 | Python | TypeScript |
|------|--------|------------|
| 变量 | `x: int = 5` | `const x: number = 5` |
| 常量 | `X: Final = 5` | `const x: number = 5` (不可重新赋值) |
| 可变变量 | `x = 5` | `let x: number = 5` |
| 函数 | `def add(a: int, b: int) -> int:` | `function add(a: number, b: number): number { return a + b }` |
| 箭头函数 | `add = lambda a, b: a + b` | `const add = (a: number, b: number): number => a + b` |
| 列表 | `xs: list[int] = [1, 2, 3]` | `const xs: number[] = [1, 2, 3]` |
| 字典 | `d: dict[str, int] = {"a": 1}` | `const d: Record<string, number> = { a: 1 }` |
| 类 | `class Foo: ...` | `class Foo { ... }` |
| 导入 | `from lib.api import runOptimize` | `import { runOptimize } from "@/lib/api"` |
| 可选值 | `x: int \| None = None` | `let x: number \| null = null` |
| 字符串 | `f"Hello {name}"` | `` `Hello ${name}` `` |
| 布尔值 | `True`, `False` | `true`, `false` |
| None/null | `None` | `null` (外加 `undefined`) |
| 打印 | `print(x)` | `console.log(x)` |

Python 开发者最容易绊倒的几个差异：

- **花括号和分号**: TypeScript 用 `{}` 包裹代码块，语句以 `;` 结尾（通常可省略）。
- **`const` vs `let`**: `const` 声明的引用不可重新赋值（类似 `Final`，但对象内部属性仍可修改），`let` 可重新赋值。本项目中 `const` 用于绝大多数局部变量。
- **两个空值**: `null`（有意为空）和 `undefined`（未定义）。后端 JSON 序列化不保留 `undefined`，因此类型契约中 `Optional[X]` 对标 `X | null` 而非 `X | undefined`。

### 2.2 类型注解：编译时检查，运行时消失

TypeScript 的座右铭是"类型在编译后被擦除"——类型注解不会出现在生成的 JavaScript 中，也不在运行时生效。这与 Python 的 type hints 理念相同，但 TypeScript 编译器 (`tsc`) 在代码运行**之前**就会拒绝类型错误。

```typescript
// 基本类型
const count: number = 42;
const name: string = "default-001";
const isValid: boolean = true;
const items: string[] = ["coal_chp", "gas_boiler"];
const mapping: Record<string, number> = { coal_chp: 200, gas_boiler: 150 };

// 函数参数与返回值
function annualizeCost(capex: number, discountRate: number, lifetime: number): number {
    return capex * discountRate / (1 - Math.pow(1 + discountRate, -lifetime));
}
```

### 2.3 Interface：编译时的 Pydantic

TypeScript 的 `interface` 类似 Python 的 Pydantic `BaseModel`，但区别有两点：(1) interface 只在编译时存在，不产生运行时验证；(2) interface 不强制实例化——任何形状匹配的对象都满足 interface（即"结构化类型"或"鸭子类型"）。

从 `frontend/types/scenario.ts` 提取的真实例子：

```typescript
// TypeScript interface — 等价于 Pydantic SitingConstraints
export interface SitingConstraints {
    solarMaxMw: number;
    waterSourceAvailable: boolean;
    wasteHeatMaxMw: number;
    aquiferAvailable: boolean;
    boreholeAvailable: boolean;
}

// 嵌套 interface — 等价于 Pydantic ZoneConfig
export interface ZoneConfig {
    id: string;
    name: string;
    buildingArchetypes: BuildingArchetypeRef[];
    siting: SitingConstraints;
    existingSources: Record<string, number>;  // {sourceType: capacityMw}
}
```

对比 Python 端 (`thermanexus/config/models.py`) 的等价定义：

```python
class SitingConstraints(BaseModel):
    solar_max_mw: float = 0.0
    water_source_available: bool = False
    waste_heat_max_mw: float = 0.0
    aquifer_available: bool = False
    borehole_available: bool = False
```

注意同步规则：Pydantic `snake_case` (Python) 转换为 TypeScript `camelCase`；Pydantic `Optional[X]` 转换为 TypeScript `X | null`；Pydantic `Literal["a","b"]` 转换为 TypeScript `"a" | "b"`。

### 2.4 联合类型与字面量类型

TypeScript 的联合类型 `A | B` 几乎与 Python 的 `Union[A, B]` 对应，区别是 TypeScript 支持字面量联合类型（等价于 Python `Literal`）：

```typescript
// 等价于 Python: Literal["optimal", "infeasible", "timeout", "error"]
type SolveStatus = "optimal" | "infeasible" | "timeout" | "error";

// 等价于 Python: Union[str, None] 即 Optional[str]
let errorMessage: string | null = null;
```

本项目中 `OptimizeResult` 的 `status` 字段用到了字面量联合：

```typescript
export interface OptimizeResult {
    status: "optimal" | "infeasible" | "timeout" | "error";
    // ...
}
```

### 2.5 泛型（Generics）

TypeScript 泛型对应 Python 的泛型（`list[T]`、`dict[K, V]`）。常见形式：

```typescript
// Promise<T> 对应 Python 的 Coroutine[Any, Any, T] 或 Awaitable[T]
async function runOptimize(scenarioId: string): Promise<OptimizeResult> {
    const res = await fetch(`/api/optimize`, { method: "POST", body: JSON.stringify(...) });
    return res.json();  // 返回类型为 OptimizeResult
}

// Record<K, V> 对应 Python dict[K, V]
const capacities: Record<string, Record<string, number>> = {
    coal_chp: { zone_a: 150, zone_b: 80 },
    gas_boiler: { zone_a: 50, zone_b: 60 },
};
```

### 2.6 strict 模式与 noUncheckedIndexedAccess

`tsconfig.json` 启用了 `"strict": true` 和 `"noUncheckedIndexedAccess": true`。后者的效果是：对 `Record` 或数组的索引访问，返回类型自动带上 `| undefined`（因为键可能不存在）：

```typescript
const capacities: Record<string, number> = { coal_chp: 150 };

// noUncheckedIndexedAccess 下，这行会报类型错误：
// const coalMw: number = capacities["coal_chp"];  // 错误: 'number | undefined' 不可赋值给 'number'

// 正确做法：先检查再使用
const coalMw = capacities["coal_chp"];
if (coalMw !== undefined) {
    console.log(`Coal CHP: ${coalMw} MW`);
}

// 或者用可选链 + 空值合并
const gasMw = capacities["gas_boiler"] ?? 0;  // 键不存在时默认 0
```

这个配置使 TypeScript 更接近 Python `dict.get(key)` 的语义——访问不存在的键不会静默返回 `undefined`，而是强迫你处理缺失情况。

### 2.7 tsc --noEmit：type checking only

`npx tsc --noEmit` 只进行类型检查，不产生任何输出文件。这与 `mypy --strict --no-implicit-optional .` 完全对应。CI 流水线中会运行此命令，零错误是通过条件。

---

## 3. Next.js App Router 基础

Next.js 16 使用 App Router：**基于文件系统的路由**。在 `frontend/app/` 下创建目录和文件，URL 自动映射——不需要手写路由配置。

### 3.1 路由映射

| 文件路径 | URL | 说明 |
|---------|-----|------|
| `app/page.tsx` | `/` | 首页（导航 hub） |
| `app/scenario/page.tsx` | `/scenario` | 场景管理（CRUD） |
| `app/optimize/page.tsx` | `/optimize` | 一键触发优化 |
| `app/dashboard/page.tsx` | `/dashboard` | 9 图结果仪表盘 |
| `app/mpc/page.tsx` | `/mpc` | MPC 闭环仿真回放 |

每个 `page.tsx` 通过 `export default` 导出一个 React 组件：

```tsx
// app/scenario/page.tsx (简化)
export default function ScenarioPage() {
    return <main>场景管理页面</main>;
}
```

### 3.2 layout.tsx：持久的页面框架

`app/layout.tsx` 是所有页面的外层包装——头部导航栏、Tab 栏、页脚等持久 UI 放在这里。子页面通过 `children` prop 注入：

```tsx
// app/layout.tsx (简化)
export default function RootLayout({ children }: { children: React.ReactNode }) {
    return (
        <html lang="zh-CN">
            <body>
                <header>{/* 顶部栏 + TabNav */}</header>
                <main>{children}</main>
            </body>
        </html>
    );
}
```

这类似 Python Web 框架中的 "base template" 或 "layout template"——定义所有页面共享的外壳，页面内容填充到 `{children}` 的位置。

### 3.3 Server Component vs Client Component

默认情况下，App Router 中的所有组件都是 **Server Component**：它们在服务端渲染，可以 `async`，可以直接读数据库/文件系统，但不能使用浏览器 API（`useState`、`useEffect`、`onClick` 等）。

任何需要交互的组件（表单、图表、按钮事件）必须在文件顶部添加 `"use client"` 指令：

```tsx
"use client";  // 标记为 Client Component

import { useState } from "react";

export default function OptimizePage() {
    const [loading, setLoading] = useState(false);  // 允许使用 hooks

    const handleRun = () => {
        setLoading(true);
        // 调用后端 API...
    };

    return <button onClick={handleRun}>开始优化</button>;
}
```

本项目中，顶层 `layout.tsx` 是 Server Component（纯渲染，无交互），而所有 `page.tsx` 都是 Client Component（因为需要 `useState` 管理页面状态和用户交互）。Server/Client 的界线是：**有事件处理 = Client，纯静态展示 = Server**。

---

## 4. React 组件基础

### 4.1 组件即函数

React 组件是一个函数，签名是 `(props) => JSX`。JSX 是嵌在 JavaScript 中的类 HTML 语法：

```tsx
// components/charts/CapacityChart.tsx (简化)
"use client";

interface CapacityChartProps {
    capacities: Record<string, Record<string, number>>;
    zoneIds: string[];
    sourceIds: string[];
}

export function CapacityChart({ capacities, zoneIds, sourceIds }: CapacityChartProps) {
    // props 入 → 计算 → JSX 出。不发起请求，不持有全局状态。
    return (
        <div className="w-full h-64">
            {/* Recharts BarChart 渲染装机容量对比 */}
        </div>
    );
}
```

对比 Python 的等效思维模型：

```python
# 这不是真实代码，只是概念类比
def capacity_chart(capacities: dict[str, dict[str, float]], zone_ids: list[str], source_ids: list[str]) -> "JSX":
    return "<div>...</div>"
```

### 4.2 Props: 单向数据流

Props (properties) 是父组件传给子组件的数据。本项目的铁律：**Page 调用 `lib/api.ts` 获取数据 → 存入 page-level state → 以 props 传给子组件。组件绝不自发请求数据**。

从真实代码看数据流：

```tsx
// app/dashboard/page.tsx (简化——展示数据流)
export default function DashboardPage() {
    const [result, setResult] = useState<OptimizeResult | null>(null);

    const handleRun = async () => {
        const data = await runOptimize("default-001");  // lib/api.ts——唯一 fetch 入口
        setResult(data);
    };

    if (!result) return <button onClick={handleRun}>加载</button>;

    // 将 result 的子字段分别传给各图表组件
    return (
        <div className="grid grid-cols-2 gap-4">
            <CapacityChart capacities={result.capacities} zoneIds={zoneIds} sourceIds={sourceIds} />
            <CostChart costBreakdown={result.costBreakdown!} />
            <DispatchChart dispatch={result.dispatch} zoneIds={zoneIds} sourceIds={sourceIds} timestepLabels={labels} />
        </div>
    );
}
```

数据流是严格的单向树：API → Page state → props → 子组件。图表组件不知道数据的来源，只接收 props 并渲染。

### 4.3 Hooks: useState 和 useEffect

React hooks 是以 `use` 开头的特殊函数，只能在组件顶层调用（不能在条件、循环中调用）：

- **`useState(initialValue)`**: 返回 `[value, setter]`——声明组件的本地状态。当 `setter` 被调用时，组件重新渲染。
- **`useEffect(callback, deps)`**: 在组件挂载后运行副作用（如数据获取、定时器）。`deps` 数组控制何时重新运行——空数组 `[]` 表示只运行一次（类似 Python 的初始化方法）。

```tsx
"use client";
import { useState, useEffect } from "react";

export default function ScenarioPage() {
    const [scenarios, setScenarios] = useState<ScenarioMeta[]>([]);
    const [loading, setLoading] = useState(true);

    useEffect(() => {
        // 组件挂载后自动获取场景列表
        async function load() {
            try {
                const data = await listScenarios();
                setScenarios(data);
            } catch (e) {
                console.error(e);
            } finally {
                setLoading(false);
            }
        }
        load();
    }, []);  // 空依赖 = 只执行一次

    // 三态渲染...
}
```

### 4.4 三态渲染模式

每个页面组件处理三种状态：loading (加载中)、error (出错)、data (正常渲染)。这是 ThermaNexus 前端每个页面的标准模式：

```tsx
// 模式：if-else 三态分支
if (state.phase === "loading") {
    return <Skeleton />;                    // 骨架屏
}
if (state.phase === "error") {
    return <ErrorBanner message={state.message} onRetry={handleRetry} />;  // 错误 + 重试按钮
}
// state.phase === "result" — 正常渲染
return <DataView data={state.result} />;
```

本项目使用 discriminated union 实现更精确的状态。以 `dashboard/page.tsx` 为例：

```typescript
type PageState =
    | { phase: "idle" }
    | { phase: "loading" }
    | { phase: "result"; result: OptimizeResult }
    | { phase: "error"; message: string };
```

这种模式利用 TypeScript 的 narrowing 特性：在 `state.phase === "result"` 分支内，TypeScript 自动推导 `state.result` 存在，无需额外的非空断言。

### 4.5 Tailwind CSS: 原子化样式

本项目使用 Tailwind CSS——样式以 utility class 直接写在 JSX 元素上，不需要单独的 CSS 文件：

```tsx
// className 中的字符串 = 组合的 CSS 工具类
<div className="grid grid-cols-3 gap-4 p-6">
    {/* 3 列网格, 1rem 间距, 1.5rem 内边距 */}
</div>

<button className="rounded-md bg-amber-600 px-4 py-2 text-sm text-white hover:bg-amber-500">
    {/* 圆角, 琥珀色背景, 横向内边距, 竖向内边距, 小字号, 白色文字, 悬停时变亮 */}
    新建场景
</button>
```

Tailwind 的 utility-first 方式意味着你用小型、可组合的 class 构建样式，而不是为每个组件写命名 CSS。对应 Python 中我们习惯的"为每个 class 写样式文件"的反模式——但在组件化架构下，utility CSS 避免了样式与组件结构的解耦问题。

---

## 5. TypeScript 类型契约——前后端同步

### 5.1 契约文件

`frontend/types/scenario.ts` 是 TypeScript 端的前后端类型契约——它是 `thermanexus/config/models.py` 中 Pydantic 模型的手动镜像。当前约 411 行，定义了约 30 个 interface，涵盖：

- **场景定义** (约 15 个接口): `ScenarioMeta`, `SpatialConfig`, `ZoneConfig`, `PipeDef`, `EconomicParams`, `TechnologyConfig` 等
- **优化结果** (约 8 个接口): `OptimizeResult`, `CostBreakdown`, `ParetoPoint`, `MPCLog`, `MPCTimestep` 等
- **组件 Props** (约 10 个接口): `CapacityChartProps`, `NetworkEditorProps`, `MPCSliderProps` 等
- **thermasim 类型** (约 6 个接口): `GenerationParams`, `WeatherProfile`, `ControlCommand`, `Observation` 等

### 5.2 同步规则

| Pydantic (Python) | TypeScript |
|-------------------|------------|
| `snake_case` 字段名 | `camelCase` 字段名 |
| `Optional[X]` | `X \| null` |
| `Literal["a","b"]` | `"a" \| "b"` |
| `list[X]` | `X[]` |
| `dict[str, X]` | `Record<string, X>` |
| `float` / `int` | `number` |
| `bool` | `boolean` |

### 5.3 同步流程

当需要向 `ScenarioModel` 添加新字段时：

1. 修改 `contracts/scenario.py` 中的 Pydantic 模型
2. 将新字段同步到 `frontend/types/scenario.ts` 对应 interface
3. 运行 `cd frontend && npx tsc --noEmit` 验证类型一致性
4. 若新字段影响 API 响应，同步更新 `orchestration/api/schemas.py`（确保 `alias_generator=to_camel` 已配置）

后端通过 Pydantic 的 `model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)` 自动将响应 JSON 中的键转换为 camelCase，因此前端接收到的 JSON 字段名自然匹配 TypeScript interface。

---

## 6. lib/api.ts——唯一的后端通信入口

### 6.1 集中式 HTTP 客户端

`frontend/lib/api.ts` 是全项目唯一的后端通信入口。铁律：**任何组件或页面绝不直接调用 `fetch()`，所有 HTTP 通信都通过 `lib/api.ts` 导出**。

这个文件导出约 15 个带类型的 async 函数，涵盖全部后端端点（优化、MPC、仿真、管线、LLM）：

```typescript
// lib/api.ts (简化提取)
import type { Scenario, ScenarioMeta, OptimizeResult, ParetoPoint, MPCLog } from "@/types/scenario";

const BASE = "/api";                   // → orchestration 唯一后端 (FastAPI :8002)

// ── Scenario CRUD ──
export async function listScenarios(): Promise<ScenarioMeta[]> { ... }      // GET  /scenario
export async function getScenario(id: string): Promise<Scenario> { ... }    // GET  /scenario/{id}
export async function createScenario(s: Scenario): Promise<{ id: string; status: string }> { ... }  // POST /scenario
export async function updateScenario(id: string, s: Scenario): Promise<{ status: string }> { ... }  // PUT  /scenario/{id}
export async function deleteScenario(id: string): Promise<{ status: string }> { ... }  // DELETE /scenario/{id}

// ── Optimization ──
export async function runOptimize(scenarioId: string, pareto?: boolean): Promise<OptimizeResult> { ... }  // POST /optimize
export async function runPareto(scenarioId: string, nPoints?: number): Promise<{ ... points: ParetoPoint[] }> { ... }  // POST /pareto

// ── MPC ──
export async function runMPC(scenarioId: string, nSteps?: number, mode?: "lp" | "nn"): Promise<MPCLog> { ... }  // POST /mpc/run

// ── LLM (Sprint 4–5) ──
export async function runLLMChat(messages: ..., model?: string): Promise<...> { ... }  // POST /llm/chat

// ── 仿真与场景生成（orchestration 端点）──
export async function generateScenario(params: GenerationParams): Promise<GeneratedScenario> { ... }
export async function initSimulation(...): Promise<Observation> { ... }
export async function stepSimulation(cmd: ControlCommand): Promise<Observation> { ... }
```

每个函数的模式一致：

```typescript
async function fetchJSON<T>(url: string, init?: RequestInit): Promise<T> {
    const res = await fetch(url, init);
    if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new ApiError(res.status, body.detail || `API error: ${res.status}`, body.error_code);
    }
    return res.json();
}

export async function runOptimize(scenarioId: string, pareto: boolean = false): Promise<OptimizeResult> {
    return fetchJSON<OptimizeResult>(`${BASE}/optimize`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ scenario_id: scenarioId, pareto }),
    });
}
```

集中的 `fetchJSON<T>` 包装器提供了统一的错误处理（抛出 `ApiError`）、日志记录和状态码检查——避免每个组件重复实现这些逻辑。

### 6.2 为什么组件不能直接 fetch

如果每个图表组件各自调用 `fetch()`，会导致：

1. **重复请求**: 9 个图表组件各自请求同一组数据 = 9 次 HTTP 往返
2. **竞态条件**: 组件 A 的响应晚于组件 B，导致页面不一致
3. **错误处理碎片化**: 每种图表需要自己处理 loading/error/retry 逻辑
4. **类型不一致**: 每个 fetch 调用需要手动标注类型，容易出错
5. **API 变更需要改 N 处**: 修改一个端点签名意味着搜索所有组件

集中式客户端将这些问题压缩到一个文件——API 签名变更只需修改一处，类型推导从函数签名自动传播到调用方。

### 6.3 Next.js Rewrites：避免 CORS

`next.config.ts` 配置了 rewrite 代理，将 `/api/*` 请求转发到后端：

```typescript
// next.config.ts (简化)
async rewrites() {
    return [
        { source: "/api/:path*", destination: `${API_URL}/:path*` },
    ];
}
```

这意味着前端代码中使用相对路径 `/api/optimize`，Next.js 开发服务器将其代理到 `http://localhost:8002/optimize`（唯一后端 orchestration）。因为浏览器看到的是同源请求（前端和后端都从 `localhost:3000` 获取），不存在跨域问题。这种模式避免了配置 CORS 头，也使得生产部署时前端和后端可以放在同一个域名下。

---

## 7. 开发工作流（前端特有）

### 7.1 命令对照

| 操作 | Python (uv) | JavaScript (pnpm) |
|------|------------|-------------------|
| 安装依赖 | `uv sync` | `pnpm install` |
| 开发服务器 | `uv run uvicorn ... --reload` | `pnpm dev` (Next.js, hot reload) |
| 类型检查 | `uv run mypy --strict .` | `npx tsc --noEmit` |
| 测试 | `uv run pytest --cov` | `npx vitest run` (planned) |
| 构建生产包 | — | `pnpm build` |
| 代码格式化 | `uv run ruff format` | ESLint (via `pnpm lint`) |

### 7.2 完整开发循环

开发时需要启动两个终端：

```
终端 1: uv run uvicorn orchestration.api.main:app --reload      # FastAPI, port 8002（唯一后端）
终端 2: cd frontend && pnpm dev                                  # Next.js, port 3000
```

打开浏览器访问 `http://localhost:3000`。修改 `frontend/` 下的任何文件，浏览器自动热更新（无需刷新）。修改 Python 代码则 `--reload` 自动重启服务。

### 7.3 前端特定工具链

**pnpm**: JavaScript 的包管理器，类似 `uv`/`pip`。`package.json` 声明依赖（类似 `pyproject.toml` 的 `dependencies`），实际安装文件在 `node_modules/`（类似 Python 的虚拟环境 `site-packages/`，但每个项目独立）。

**next dev**: 启动开发服务器，默认监听 `localhost:3000`。内置热更新 (HMR)：修改组件源码后在浏览器中即时反映，无需手动刷新。

**TypeScript compiler**: `tsconfig.json` 配置了 `"strict": true`、`"noUncheckedIndexedAccess": true` 和 `"noEmit": true`。`tsc --noEmit` 只检查类型错误而不生成 JS 文件——Next.js 使用 SWC (Rust) 进行实际编译，比 `tsc` 快一个数量级。

**ESLint**: 类似 `ruff`，检查代码风格和潜在问题。配置在 `eslint.config.mjs`，继承 `eslint-config-next`（Next.js 官方规则集）。

### 7.4 与 P8 的关系

P8 介绍了 Python 端的工具链 (`uv`、`ruff`、`mypy`、`pytest`)。本教程的 JavaScript 工具链是对应的镜像：`pnpm` 对应 `uv`，`ESLint` 对应 `ruff`，`tsc --noEmit` 对应 `mypy --strict`，`vitest` 对应 `pytest`。两个工具链在同一个项目中并行运行，由 CI 统一执行。

---

## 8. 习题

**(a) Pydantic → TypeScript 类型转换**

给定 Python Pydantic 模型：

```python
class ScenarioMeta(BaseModel):
    scenario_id: str
    total_cost_cny: float
    is_optimal: bool
    tags: list[str]
```

写出等价的 TypeScript interface。注意 snake_case → camelCase 转换和类型映射。

**(b) 三态渲染模式**

一个页面需要显示场景列表。使用 `listScenarios()` from `lib/api.ts`，写出完整的三态渲染模式（loading / error / data）。要求：

- 使用 `useState` + `useEffect` 管理数据获取
- loading 状态显示 "加载场景列表..."
- error 状态显示错误消息 + "重试" 按钮
- data 状态渲染场景名称和 ID 的列表

**(c) 架构规则分析**

解释为什么"组件不直接调用 fetch()"是一条架构规则。假设 scatter 模式（每个图表组件各自 fetch），分析以下方面：

- 请求数量（9 个图表 vs 1 个 page）
- 响应数据一致性
- 错误处理和重试的复杂度
- API 签名变更的影响范围（修改 runOptimize 的签名需要改动多少文件）

**(d) noUncheckedIndexedAccess 安全访问**

`OptimizeResult.capacities` 的类型是 `Record<string, Record<string, number>>`。在 `noUncheckedIndexedAccess` 启用的情况下，写出安全获取某热源在某个分区装机容量的 TypeScript 代码。假设热源键 `"air_source_hp"` 和分区键 `"zone_b"` 都可能不存在。

---

> **本文承诺**: 读完本文后，你应当能够：(1) 阅读并基本理解 `frontend/` 下所有 `.ts` 和 `.tsx` 文件；(2) 理解 TypeScript interface 与 Pydantic 模型的对应关系；(3) 跟踪数据从后端 API 到页面再到图表组件的完整路径；(4) 在新增 API 端点时，同时修改 `lib/api.ts` 和 `types/scenario.ts` 两个文件。
