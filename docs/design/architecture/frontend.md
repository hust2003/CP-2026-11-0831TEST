# 前端架构

> 拆分自 [architecture-overall.md](../architecture-overall.md)
## 6. 前端架构 (frontend/)

Next.js 16 App Router——全部交互组件, 零业务计算。所有计算在服务端，浏览器仅负责展示与交互。

### 6.1 组件树与数据流

```
Page (owns all state, calls lib/api.ts)
  ├─ NetworkEditor       ← props: zones, pipes, onPipesChange
  ├─ FlowAnimation       ← props: flows (per pipe, per timestep), pipes
  ├─ CapacityChart       ← props: OptimizeResult
  ├─ DispatchChart       ← props: OptimizeResult
  ├─ CostChart           ← props: OptimizeResult
  ├─ EmissionChart       ← props: OptimizeResult
  ├─ StorageChart        ← props: OptimizeResult
  ├─ ParetoChart         ← props: ParetoPoint[]
  ├─ SankeyChart         ← props: OptimizeResult
  ├─ LoadDurationChart   ← props: OptimizeResult
  ├─ HeatmapChart        ← props: OptimizeResult
  ├─ MPCDashboard        ← props: MPCLog
  │     └─ MPCSlider     ← props: playing, speed, step + setters
  └─ LLMChat             ← props: scenarioId
        ├─ LLMSettings   ← preferred model (仅存用户偏好)
        └─ LLMDiff       ← optional: before/after scenario diff
    持久化: messages[] + scenario snapshot + tool_call_log[]
    (对话恢复时三者同时加载, 保证上下文一致)
```

**数据流规则**：
1. Page 调用 `lib/api.ts` 获取数据 → 存入 page-level state
2. Page 将数据作为 props 传给子组件
3. 组件从不自己 fetch——纯 `(props) => JSX`
4. NetworkEditor 和 FlowAnimation 通过共享 page state 通信（`pipes` 和 `flows`）
5. 图表组件共享 `OptimizeResult` 接口，不共享 base class

### 6.2 页面路由

| 路由 | 页面 | 状态 | 职责 |
|------|------|------|------|
| `/` | 首页 | 骨架 | 导航 hub——4 个入口链接 |
| `/scenario` | 场景管理 | 骨架 | 预设选择器 + JSON 上传 + 表单编辑器 |
| `/optimize` | 优化计算 | 骨架 | 一键触发按钮 + 进度条 + solver 状态 |
| `/dashboard` | 结果仪表盘 | 骨架 | 9 图表网格 + CMV（Coordinated Multiple Views）联动 |
| `/mpc` | MPC 演示 | 骨架 | 3 面板 (dispatch + indoor temp + SOC) + 回放控件 |

每页处理三态：loading（骨架屏）/ error（错误信息 + 重试）/ data（正常渲染）。

### 6.3 类型契约

`frontend/types/scenario.ts` 与 `thermanexus/config/models.py` 手动同步——TypeScript 接口是前后端契约的 TypeScript 侧表达。

**同步规则**：
- Pydantic `snake_case` → TypeScript `camelCase`
- Pydantic `Optional[X]` → TypeScript `X | null`
- Pydantic `Literal["a","b"]` → TypeScript `"a" | "b"`
- 修改流程：`models.py` 先行 → 同步 `scenario.ts` → `tsc --noEmit` 验证

### 6.4 LLM 协驾架构

LLM 协驾系统允许用户通过自然语言对话修改场景参数、触发优化、解读结果。LLM 通过 function calling 与 `thermanexus/` 交互。

```
┌─────────────────────────────────────────┐
│            LLMChat (frontend)            │
│  ┌─────────────────────────────────┐    │
│  │  Messages + Tool Call Cards     │    │
│  │  "Add 20MW solar in zone_a"    │    │
│  └─────────────┬───────────────────┘    │
│                │ POST /llm/chat          │
│                │                         │
│  持久化 (localStorage / IndexedDB):       │
│  ├─ messages[]        — 完整对话历史      │
│  ├─ scenario snapshot — 当前场景 JSON     │
│  └─ tool_call_log[]   — 已执行的工具调用  │
│      (对话恢复时三者同时加载, 确保 LLM     │
│       上下文与场景状态一致)               │
└────────────────┼────────────────────────┘
                 │
┌────────────────┴────────────────────────┐
│       lib/llm.ts (frontend)              │
│  Function calling loop:                  │
│  1. Send user msg + tools → LLM          │
│  2. If tool_call → execute locally       │
│     (lib/scenario-tools.ts)              │
│  3. Send tool result → LLM               │
│  4. Repeat until LLM responds            │
└────────────────┼────────────────────────┘
                 │
┌────────────────┴────────────────────────┐
│   lib/scenario-tools.ts (frontend)       │
│   12 tools (JSON Schema + Zod + exec):   │
│   addSource, removeSource,               │
│   modifyCapacity, modifyStorage,         │
│   modifyPipe, modifyEconomicParam,       │
│   modifyComfort, runOptimize,            │
│   compareResults, explainResult,         │
│   diagnoseInfeasibility,                 │
│   suggestImprovement                     │
└─────────────────────────────────────────┘
```

**LLM 作为优化协驾**（非仅参数编辑）：当 `optimization/` 全部实现后，LLM 获得 solver 输出读取权限——目标值、约束对偶价格、binding constraint 集合、Pareto 形状、infeasibility 诊断。LLM 可执行闭环：分析 slack → 提议容量调整 → 重解 → 比较结果——自动迭代寻找更优配置。

**读工具扩展**（PLANNED §8.2.1, Sprint 4）：`frontend/lib/scenario-tools.ts` 新增 5 个读工具（~200 行 TypeScript）：
- `read_objective` — 读取目标值和各成本分量
- `read_dual_values` — 读取约束对偶价格（binding + non-binding）
- `read_pareto_frontier` — 读取 Pareto 前沿形状和拐点
- `read_infeasibility_report` — 读取不可行诊断（松弛约束报告）
- `read_capacity_summary` — 读取容量配置摘要

LLM system prompt 更新：新增 optimization co-pilot 角色描述 + 四类闭环工作流（解释/建议/迭代/诊断）。后端 `/llm/chat` 路由扩展：新增 `execute_optimization_tool` 处理读请求（复用已有求解器输出缓存），~50 行 Python。

**安全边界**：LLM API credentials 存储于后端 `docker-compose.yml` 环境变量——不暴露到浏览器。前端通过 `POST /llm/chat` 代理与 LLM 通信。

---

---

