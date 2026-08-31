# 温故知新，筹策可施——基于分层递阶优化的城镇供热源网荷储自适应规划寻优平台（ThermaNexus）· 软件架构文档

> 版本 1.5 · 2026-08-06 · 架构图更新：api/ → orchestration/api/（唯一后端 :8002），thermasim 进程内组合（零 HTTP）
> 版本 1.4 · 2026-07-03 · 新增水力验证模块（analysis/hydraulic_checker.py）：Hardy-Cross 环状网迭代 + 节点压力 + 临界路径 + 违规反馈；更新 §3.5 forge 管线（step 8）、§4.8 analysis/ 模块表、§7.10 水力-热力解耦验证算法
> 面向：组员、外部评审、AI agent

---

## 1. 执行摘要

### 1.1 项目身份

**温故知新，筹策可施——基于分层递阶优化的城镇供热源网荷储自适应规划寻优平台**（ThermaNexus）。

第十七届"挑战杯"全国大学生课外学术科技作品竞赛 2026 "揭榜挂帅"专项赛，选题由建科环能科技有限公司（CABR）发布。赛题核心：**既有大型集中供热系统低碳改造方案生成与评估**——保留骨干管网，优化增量投资组合（热源容量 + 储热配置 + 管网改造），在碳约束下最小化全生命周期成本。

10 人团队（能源与动力工程学院 7 + 数学与统计学院 3），导师：能源学院 × 数学学院联合指导。交付截止 2026-09-15。

### 1.2 核心命题

给定一个城市级供热系统（4–6 个空间分区、8 类候选热源、4 类储热技术、既有管网拓扑），在全年逐时热负荷、气象条件、TOU 电价、碳价格下，**同时决策**：(a) 热源与储热的最优容量组合（投资 LP）；(b) 全采暖季逐时可操作调度方案（运行 LP）；(c) 模型预测控制下的闭环动态调节策略（MPC）。三者在统一建模框架内以 LP 求解，辅以神经网络推理加速。

### 1.3 三层架构

**递归聚合分解**（项目标题核心方法）在本架构中有两层含义：(a) 空间维度：从建筑集群（微观）→ zone（介观）→ [可选 super-zone（宏观），Z>20] 的逐层聚合，以及自顶向下通过 primary LP → subtree LP 的逐层解聚分配；(b) 时间维度：从全采暖季 3624h → k-medoids 典型日（聚合），以及典型日调度结果通过 cluster weights → 全季成本估算（解聚）。Z ≤ 20 时两层分解（环-枝）已覆盖；Z > 20 时增加超图层实现三层递归（§3.1.6）。两层的环-枝分解本身即为递归聚合分解的核心载体——超图层是求解期扩展，非架构前提。

```
frontend/ (Next.js 16 + TypeScript)     ← 纯展示 + 交互
    ↕ HTTP (JSON)
orchestration/api/ (FastAPI :8002)      ← 薄 HTTP 层，无业务逻辑（唯一后端）
    ↕ import（进程内组合，零 HTTP）
thermanexus/  ←→  thermasim/            ← 核心库：全部计算（LP 求解 + NN 推理 + 仿真响应）
  forge/        ← 离散决策引擎（MILP / 启发式 / 规则 / GIS）→ 生成场景 JSON
  optimization/ ← 连续优化引擎（LP + SOS2, HiGHS）→ 消费场景 JSON → 容量 + 调度
  control/      ← MPC + 神经网络（ONNX Runtime）
    ↕ read
config/ (scenario JSON)                 ← 自包含场景文件
```

**硬依赖规则**：`thermanexus/` 零 web 依赖；`orchestration/api/` 零业务逻辑；`thermasim/` 零 HTTP（纯库，由 orchestration 进程内组合）；`frontend/` 零 `thermanexus/` 直接引用。所有计算在服务端完成，浏览器仅负责展示与交互。forge/ 与 optimization/ 在代码层面解耦——互不 import。管径枚举和聚合审计通过函数注入（`solve_fn: Callable`）获得求解能力；迭代闭环由编排层控制（详见 §4.4）。

### 1.4 三个设计线程

**空间分解**：一次环/枝网为介观拓扑（~6 节点），二次枝网为微观拓扑（每 zone 3–5 建筑集群）。环-枝层级耦合（Z > 20 时可选超图第三层——参见推导 12），仿真精度下沉至建筑级，同时保持 LP 可解。

**时间闭环**：投资 LP（典型日聚类，|T| = 144–576 h）→ 运行 LP（全采暖季 3624 h，验证投资决策的运营可行性）→ MPC（48 h 滚动时域，1 h 控制步长，闭环验证鲁棒性）。三级时间尺度互为验证。

**数字交付**：Docker Compose 一键部署——FastAPI + HiGHS + ONNX Runtime 单容器，端口 8002 暴露。零 mock 数据，每个图表由 `thermanexus/` 库实时计算驱动。

### 1.5 关键技术特征

| 特征 | 技术手段 | 所在章节 |
|------|---------|---------|
| 纯 LP + 离散决策分离 | optimization/ 采用 LP + SOS2（纯连续变量）；forge/ 采用 MILP / 启发式 / 规则处理离散决策（拓扑/选址/分类/管径），通过 optional dependency group 隔离 | §7.1, §7.12 |
| 两阶段分解 | 投资 LP（k-medoids 典型日）→ 运行 LP（全季节验证） | §7.2 |
| 多目标权衡 | ε-约束法 Pareto 前沿（非加权和） | §7.3 |
| 层级网络 | 环/枝（一次网）+ 枝网（二次网）+ 可选超图（Z>20）→ 超大城市可解 | §7.4 |
| 场景自动生成 | forge/ 从城市坐标 + 建筑分布 + OSM 路网自动生成场景 JSON（拓扑 + 选址 + 分区 + 分类 + 管径选型）；用户可跳过直接手写 JSON | §3.5, §4.4 |
| MPC 双模式 | LP 模式（始终正确，<0.5 s）+ NN 模式（<15 ms，LP 训练数据驱动） | §7.5 |
| 数据源抽象 | 物理模型 / 历史 SCADA / 混合校准——三源统一接口 | §7.6 |
| 统一空间选址 | 每 zone 的 `siting` 约束——不可用技术零容量，LP 自然排除 | §7.7 |
| GIS 驱动管段 | Delaunay 三角化 → 道路/河流过滤 → 候选管段集 | §7.8 |
| 热产消者 | 建筑反向潮流——移除 `max(·,0)` 钳位，兼容 4GDH | §7.9 |
| 水力验证 | 热力 LP → Hardy-Cross 环路迭代 → 节点压力 + 临界路径 → 流速/压力/泵扬程校核 → 违规反馈 → 红绿管段可视化 | §7.10, §4.8 |
| 多范式拓扑 | 南部场景混合：集中环网 + 微网 + 独立热泵——单场景多图 | §7.11 |
| LLM 协驾 | 读取 solver 输出（duals、binding constraints、Pareto）→ 诊断 + 提议 + 重解 | §6.4 |
| 神经网络加速 | TFT 负荷预测 (~5M) + ResMLP 策略 (~1.3M) → ONNX → 推理 <15 ms | §9.3 |
| 热启动加速 | MLP 预测 active constraint set → HiGHS `setBasis()` → 30–120 s → 10–40 s | §9.2 |
| 跨学科模块 | GSM 储能下界、LMP 分解、自适应分段、社区检测、MILP-LP 紧性 | §4.10 |

### 1.6 赛题策略矩阵

赛题评分维度及 ThermaNexus 对应策略：

| 评分项 | 分值 | ThermaNexus 解法 | 覆盖章节 |
|--------|------|-----------------|---------|
| 源-网-荷-储全链条 | 50 | 8 源 + 4 储 + looped-branched 层级 + 分段线性化 + 水力可行性 + 空间选址 | §3, §4, §10 |
| 多尺度耦合 | 25 | 递归聚合-解聚：建筑 → 树 → 图 → 可选超图（Z>20）；数据校准 1R1C 每集群 | §3.1, §4.3 |
| 数字化规划工具 | 必选 | Next.js 16 + FastAPI + Docker Compose，浏览器即用 | §5, §6, §11 |
| 多目标寻优 | 25 | ε-约束 Pareto + 热启动 MLP + MILP-LP 紧性验证 | §7.3, §9.2 |
| 多场景对比 | 15 | 3 预设场景（北方改造 / 小城市清洁 / 南方新建）+ GIS 驱动管段 | §3.4 |
| 敏感性分析 | 15 | `analysis/sensitivity.py` 参数扫描，Sprint 5 | §4.8 |
| 测试覆盖率 ≥80% | 10 | pytest `--cov-fail-under=80` CI 门禁；2026-07-31 全量回归 1341 passed / 16 skipped / 2 failed（macOS 独有 `os.sched_getaffinity`，Linux 应过） | §12 |
| MPC 闭环（加分项） | bonus | TFT + ResMLP + projection LP，LP fallback 始终可用 | §4.7, §8.2 |
| 三项特色功能（加分项） | bonus | 灵活性改造 + 跨季节储热 (PTES/BTES/ATES) + 碳捕集 + 建筑产消者 + 水力收敛动画 | §7.9, §7.10, §7.11 |

### 1.7 文档结构

本文档共 15 章 + 4 附录。第 2–3 章描述系统全景和领域模型；第 4 章详述核心库 (`thermanexus/`) 的每层架构；第 5–6 章覆盖 API 与前端；第 7 章记录关键设计决策及其替代方案；第 8–9 章描述数据流与计算架构；第 10 章详述约束 factory（C1–C18 + 附加工厂，见 [thermanexus-core.md](architecture/thermanexus-core.md) §10）；第 11–12 章覆盖部署与测试；第 13–14 章给出开发路线图与风险分析；第 15 章为附录。

**阅读路径**：
- 外部评审 → §1 → §2 → §3 → §7 → §9 → §14
- 新组员入职 → §1 → §2 → §4（自己负责的包）→ §10
- AI agent 开发模块 → §4 对应子节 + §10 + 附录 B
- 架构评审 → §1 → §7（全部）→ §9 → §14

### 1.8 双引擎架构

ThermaNexus 的计算核心由两个同级引擎组成。**forge/**（离散决策引擎）负责从城市空间数据生成场景 JSON——管网拓扑（Steiner MILP / Delaunay+GIS）、站址优化（热源站 MILP + 热力站 MST + 储热站 GIS）、时空聚类（k-medoids + OPTICS）、范式分类（规则引擎）、管径选型（离散枚举）、诊断验证（HI + 聚合审计 + Leiden）。**optimization/**（连续优化引擎）负责从场景 JSON 出发，以纯 LP + SOS2 求解最优容量配置与全采暖季调度方案。两者代码解耦——forge/ 不 import optimization/，反之亦然。管径枚举和聚合审计需跑投资 LP 验证——通过函数注入（`solve_fn: Callable`）由编排层（API/scripts）提供求解能力，迭代循环在编排层控制，不在 forge 内部。用户也可跳过 forge/ 直接手写 JSON。Forge MILP 求解器通过 optional dependency group 隔离。

### 1.9 2026-07 增量特性索引

本文档 §3–§15 及各子文档为 2026-07-15 快照；7 月下半月的增量特性以各设计 spec 为权威，索引如下：

| 特性 | 日期 | 权威 spec |
|---|---|---|
| 利旧匹配 + 换热站/二级网（C18、四维 reuse 评分、route_compare 两阶段三维 Pareto、greenfield 工具） | 07-31 | [specs/2026-07-31-legacy-reuse-scoring-design.md](../superpowers/specs/2026-07-31-legacy-reuse-scoring-design.md) |
| NN 训练实装（TFT + ResMLP 训练管线 + ONNX 导出） | 07-21 | [specs/2026-07-21-nn-training-implementation-design.md](../superpowers/specs/2026-07-21-nn-training-implementation-design.md) |
| 前端改版（新路由 solve/plan/prepare/topology/validate/compose/dev-hub） | 07-29 | [specs/2026-07-29-frontend-design.md](../superpowers/specs/2026-07-29-frontend-design.md) |
| composer 输出重构 + 虚拟城市生成 | 07-23/28 | [specs/2026-07-23-composer-output-refactoring-design.md](../superpowers/specs/2026-07-23-composer-output-refactoring-design.md)、[specs/2026-07-28-virtual-city-design.md](../superpowers/specs/2026-07-28-virtual-city-design.md) |
| 竞赛差异化包 + 模型鲁棒性修复 | 07-30 | [specs/2026-07-30-competition-differentiation-design.md](../superpowers/specs/2026-07-30-competition-differentiation-design.md)、[specs/2026-07-30-model-robustness-fixes-design.md](../superpowers/specs/2026-07-30-model-robustness-fixes-design.md) |

---

## 2. 系统全景

### 2.1 三层架构总图

ThermaNexus 采用严格的三层物理分离架构——展示层、应用层、领域层各自独立部署，通过明确的协议通信：

```
┌─────────────────────────────────────────────────────────────────────┐
│                     frontend/ (Next.js 16 + TypeScript)              │
│                     Browser — 纯展示 + 交互                          │
│                                                                      │
│  app/                          components/                          │
│  ├─ layout.tsx                 ├─ charts/ (9 图表)                   │
│  ├─ page.tsx (首页)            ├─ network/ (管网编辑 + 流动画)       │
│  ├─ scenario/ (场景管理)       ├─ mpc/ (MPC 仪表盘 + 回放)          │
│  ├─ optimize/ (优化运行)       └─ llm/ (LLM 对话 + 设置)             │
│  ├─ dashboard/ (结果仪表盘)                                         │
│  └─ mpc/ (MPC 演示)           lib/                                  │
│                                 ├─ api.ts (HTTP client, 唯一 fetch 出口) │
│                                 ├─ onnx.ts (ONNX Runtime Web)       │
│                                 ├─ llm.ts (function calling loop)   │
│                                 └─ scenario-tools.ts (12 tool defs) │
│                                types/                               │
│                                 └─ scenario.ts (TS 接口, 与后端契约)  │
└──────────────────────┬──────────────────────────────────────────────┘
                       │ HTTP (JSON) — 绝不直接 fetch; 统一走 lib/api.ts
                       │
┌──────────────────────┴──────────────────────────────────────────────┐
│         orchestration/api/ (FastAPI :8002 — 唯一后端)                │
│                     uvicorn — 薄 HTTP 层, 零业务逻辑                  │
│                                                                      │
│  main.py                  routes/                                    │
│  ├─ FastAPI app           ├─ optimize.py  POST /optimize            │
│  ├─ CORS 配置              ├─ pareto.py    POST /pareto              │
│  ├─ ONNX 模型加载 (启动时)  ├─ mpc.py       POST /mpc/run            │
│  └─ 生命周期管理            ├─ scenario.py  CRUD /scenario           │
│                           └─ llm.py       POST /llm/chat            │
│                          schemas.py                                  │
│                           └─ Pydantic request/response models       │
└──────────────────────┬──────────────────────────────────────────────┘
                       │ import (Python 模块导入)
                       │
┌──────────────────────┴──────────────────────────────────────────────┐
│               thermanexus/ (Python 3.14 — 零 web 依赖)               │
│               全部计算: 离散决策 + LP 求解 + NN 推理 + 数据分析         │
│                                                                      │
│  config/          physics/         forge/           optimization/    │
│  ├─ models.py     ├─ building.py   ├─ topology.py   ├─ constraints.py│
│  ├─ model_input.py├─ heat_source.py├─ siting.py     ├─ investment.py │
│  └─ scenario.py   ├─ storage.py   ├─ clustering.py ├─ operation.py  │
│                   ├─ storage.py    ├─ clustering.py ├─ operation.py  │
│                   ├─ network.py    ├─ classification.py├─ solver.py  │
│                   ├─ distribution.py├─ pipe_sizing.py├─ objectives.py│
│                   ├─ piecewise.py  └─ diagnostics.py├─ pareto.py     │
│                   └─ capture_unit.py                ├─ retrofit.py   │
│                                      control/        ├─ capture.py   │
│  data/            analysis/         ├─ mpc.py        └─ benchmarks.py│
│  ├─ weather.py    ├─ economics.py   ├─ forecast.py                   │
│  ├─ demand.py     ├─ emissions.py   └─ train.py      visualization/  │
│  ├─ loader.py     ├─ metrics.py                      ├─ plots.py     │
│  └─ demand_source.py├─ sensitivity.py                ├─ pareto_plot.py│
│                      └─ decision.py                  └─ sankey.py    │
│                                                                      │
│  外部依赖: Pyomo + HiGHS (LP/MILP 求解) + PyTorch (NN 训练)            │
│           + ONNX Runtime (推理) + NumPy + Pydantic + osmnx + shapely  │
│  forge/ 可选依赖 (optional group): Gurobi / COPT (MILP 加速, 学术许可) │
└──────────────────────┬──────────────────────────────────────────────┘
                       │ read (JSON 文件读取)
                       │
┌──────────────────────┴──────────────────────────────────────────────┐
│               config/ (scenario JSON — 自包含场景文件)                 │
│                                                                      │
│  default.json           small_city_clean.json   southern_new_build.json │
│  techno_economic.json   (技术经济参数目录)                             │
└─────────────────────────────────────────────────────────────────────┘
```

### 2.2 依赖规则

三层之间的依赖是**单向且不可逆**的。违反任何一条规则即视为架构退化。

#### 2.2.1 层间规则

| # | 规则 | 理由 |
|---|------|------|
| R1 | `frontend/` 禁止 `import` 任何 Python 模块 | 前端运行在浏览器，物理隔离 |
| R2 | `frontend/` 禁止直接 `fetch()`——所有 HTTP 通信走 `lib/api.ts` | 单点控制错误处理、重试、日志 |
| R3 | `api/` 禁止包含业务逻辑——仅做参数校验、路由、响应序列化 | 保持 HTTP 层可替换（如换为 gRPC） |
| R4 | `thermanexus/` 禁止 `import` `api/` 或 `frontend/` | 核心库不依赖 web 框架 |
| R5 | `thermanexus/` 禁止 `import` 任何 web 框架（FastAPI, Flask 等） | 保持纯计算 |

#### 2.2.2 包级规则（thermanexus/ 内部）

```
config/          ← 零内部依赖（含 ModelInput 纯数据 dataclass）
  ↓
physics/         ← 只依赖 config/
  ↓
data/            ← 依赖 config/ + physics/
  ↓               ↘
forge/           ← 依赖 config/ + physics/ + data/（不 import optimization/；
optimization/    ← 依赖 config/ + physics/（不 import forge/；
  ↓                 solve 通过函数注入获得；迭代由编排层控制）
control/         ← 依赖 optimization/ + physics/
analysis/        ← 依赖 config/（纯后处理, 零 physics 依赖）
visualization/   ← 依赖 analysis/（matplotlib, 非 web 路径使用）
```

| # | 规则 | 违规示例 |
|---|------|---------|
| R6 | physics/ 禁止 import optimization/ | 物理模型不依赖 LP 形式——COP 计算独立于投资决策 |
| R7 | optimization/ 禁止 import data/ | LP 构建不直接调数据管线——数据通过 Pyomo Param 注入。forge/ 是离散决策引擎，位于 data/ 上游（生成场景 JSON），不在 data/ 与 optimization/ 之间。无 forge 时 API route 直接调用 data/ 管线生成 demand[t,z] → 注入 Pyomo Param |
| R8 | analysis/ 禁止 import optimization/ | 后处理不持有 Pyomo model 引用——纯函数: 数据进, 数字出 |
| R9 | 同级模块间禁止互相 import（除非显式论证必要性） | `heat_source.py` 不 import `storage.py` |
| R10 | `__init__.py` 仅导出 public API——内部 helper 以 `_` 前缀 | — |
| R11 | forge/ 禁止 import optimization/ | 通过函数注入接收 `solve_fn: Callable`——迭代由编排层控制，不在 forge 内部 |
| R12 | optimization/ 禁止 import forge/ | LP 消费的场景 JSON 来源无关——可来自 Forge, 也可用户手写 |
| R13 | analysis/ 禁止 import forge/ | 诊断工具（HI、聚合审计、Leiden）已归入 forge/diagnostics.py |
| R14 | forge/ 各模块独立可启用 | `clustering.py` 不依赖 `topology.py`; 用户可跳过任意模块——场景 JSON 已有对应字段则自动跳过 |

#### 2.2.3 前端内部规则

```
types/scenario.ts     ← 零依赖（纯接口定义）
  ↓
lib/api.ts            ← 依赖 types/
  ↓
components/*          ← 每个组件: props in, JSX out, 无副作用
pages/*               ← 组合组件, 管理 page-level state, 调用 lib/api.ts
```

| # | 规则 |
|---|------|
| R11 | 组件不直接 fetch——数据通过 props 传入或 page-level hook 获取 |
| R12 | 组件间不直接通信——NetworkEditor ↔ FlowAnimation 通过共享 page state |
| R13 | 图表组件共享 `OptimizeResult` 接口，不共享 base class |
| R14 | `any` 类型禁用（`tsconfig.json` strict + noUncheckedIndexedAccess） |

### 2.3 技术栈

| 层 | 技术 | 版本 | 用途 |
|----|------|------|------|
| 前端框架 | Next.js (App Router) | 16 | 全页面路由 + SSR |
| 前端语言 | TypeScript | 5.x strict | 类型安全 |
| 图表 | Recharts | 2.x | 声明式 React 图表（Bar, Area, Line, Pie, Scatter） |
| 管网编辑 | Cytoscape.js | 3.x | 拖拽节点 + 边编辑 |
| 流动画 | WebGPU (wgpu / raw) | — | 管段粒子流动画 |
| GIS 底图 | MapLibre GL JS (BSD) | — | 可选 GIS 叠图, 无 API key |
| 样式 | Tailwind CSS | 3.x | 原子化 CSS |
| 后端框架 | FastAPI | 0.115+ | 异步 HTTP API |
| 后端语言 | Python | 3.14 | 全部计算 |
| 数据校验 | Pydantic | ≥2 | 请求/响应 + 场景 JSON 校验 |
| 优化建模 | Pyomo | 6.10+ | LP 模型构建 |
| 离散决策建模 | Python (forge/) | — | MILP / 启发式 / 规则 / GIS |
| LP 求解器 | HiGHS | 1.10+ | optimization/ 纯 LP 求解（SOS2 原生支持）；forge/ MILP 模块亦可使用 HiGHS MILP 模式 |
| MILP 求解器 (可选) | Gurobi / COPT (学术许可) | — | forge/ topology + siting MILP 加速；通过 optional dependency group 隔离, 不影响 optimization/ 依赖 |
| 分段线性化 | SOS2 (HiGHS 原生支持) | — | 替代二进制变量, optimization/ 纯 LP |
| 神经网络训练 | PyTorch | 2.6+ | TFT + ResMLP 训练（离线） |
| 神经网络推理 | ONNX Runtime | 1.20+ | 服务端推理 (Python) + 浏览器端推理 (Web, wasm fallback) |
| 包管理 (Python) | uv | 0.11+ | 依赖管理 + 虚拟环境 |
| 包管理 (TS) | pnpm | 9+ | 快速安装 + lockfile |
| 容器化 | Docker Compose | v2 | 单命令部署 |
| Lint (Python) | ruff | 0.11+ | E/F/I/N/UP/B/SIM/C4 |
| 类型检查 (Python) | mypy | 1.14+ | `--strict` |
| 类型检查 (TS) | tsc | 5.x | `--noEmit` |
| 测试 (Python) | pytest | 8+ | `--cov-fail-under=80` |
| 测试 (TS) | Vitest / Jest | — | 组件 + 集成测试 |

### 2.4 关键外部接口

| 接口 | 方式 | 格式 | 用途 |
|------|------|------|------|
| 气象数据 | Open-Meteo API (免费, CC-BY 4.0) | JSON (ERA5 再分析) | 室外温度 / 湿度 / 风速 / 太阳辐射 |
| 地图数据 | OpenStreetMap (免费, ODbL) | PBF/GeoJSON (via osmnx) | 道路网络 → 管段路径长度; 河流/地质层 → GIS 过滤 |
| 历史负荷 | CABR 平台 CSV / Parquet | 表格 (SCADA 导出) | `HistoricalDemandSource` 输入 |
| LLM API | OpenAI-compatible (via backend proxy) | JSON (chat completions) | LLM 协驾对话——credentials 存后端 env vars, 不暴露浏览器 |
| 电价曲线 | CABR 平台默认 (北京 TOU) 或用户上传 | JSON (`electricity_price_profile`) | 储热套利 + 热泵调度优化 |

---

---


---

## 子文档

§3–§15 按模块拆分至 `docs/design/architecture/`：

| [领域模型与数据组织](architecture/domain-and-data.md) |
| [thermanexus 计算引擎](architecture/thermanexus-core.md) |
| [后端 API](architecture/backend-api.md) |
| [前端架构](architecture/frontend.md) |
| [关键设计决策](architecture/design-decisions.md) |
| [部署、测试与工程管理](architecture/infrastructure.md) |
| [thermasim 仿真平台](architecture/thermasim.md) |

主文件保留 §1–§2，作为系统总览入口。带 § 锚点的外部引用请对照映射表定位：

| 原 § | 子文件 |
|------|--------|
| §3, §8 | [领域模型与数据组织](architecture/domain-and-data.md) |
| §4, §9, §10 | [thermanexus 计算引擎](architecture/thermanexus-core.md) |
| §5 | [后端 API](architecture/backend-api.md) |
| §6 | [前端架构](architecture/frontend.md) |
| §7 | [关键设计决策](architecture/design-decisions.md) |
| §11–§15 | [部署、测试与工程管理](architecture/infrastructure.md) |
