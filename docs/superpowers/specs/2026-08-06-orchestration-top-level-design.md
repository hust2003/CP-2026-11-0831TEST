# 2026-08-06 orchestration 顶级编排层重构设计

状态：brainstorming 定稿，待实施计划（writing-plans）

## 背景与现状

- `thermanexus/orchestration/` 是 thermanexus 内部子包（2026-08-04 建立，见
  `2026-08-04-mpc-thermasim-closed-loop-design.md`），仅承载闭环装配 + MPC 闭环。
- frontend 目前**直连两个后端**：`thermanexus:8000`（14 组路由：scenario/optimize/
  operation/pareto/sensitivity/mpc/network/hydraulic/compare/diagnostics/forge/
  compose/validate/llm）+ `thermasim:8001`（/simulate/init、/simulate/step、
  /scenario/generate、/health）。
- 编排层逻辑被埋在 thermanexus 内部，HTTP 面分散在两个端口——「编排层」在架构上
  不成立。

## 目标 / 非目标

**目标**：orchestration 提升为**顶级模块**，成为**唯一后端服务**；thermanexus 与
thermasim 纯库化（删除各自 `api/` 目录，不再挂端口）；frontend 只接入 orchestration。

## 决策记录（brainstorming 问答锁定）

| 决策点 | 选择 | 理由 |
|---|---|---|
| 形态 | orchestration = 唯一后端服务（:8002）；thermanexus/thermasim = 纯库（无端口） | frontend 单入口；关注点分离终态 |
| 端点承载 | A 全量搬迁：14 组路由 + 4 端点全部并入 orchestration，删两个 `api/` | 彻底纯库化，无中间态残留 |
| 范围 | C 搬迁 + 显式 Pipeline + 无解诊断 | 「战略指挥层」答辩叙事的代码级体现 |
| Pipeline 形态 | A 一键端点 `/pipeline/run`（分步端点保留） | 答辩可现场演示完整决策流程 |
| 时序 | B 与 S1 并行：基于当前 main 开 worktree | 立即开始；冲突（集中 M2）由 git 处理 |

## 顶层形态与依赖图

```
┌──────────────┐   HTTP    ┌───────────────────────────────────┐
│   frontend   │──────────▶│   orchestration (FastAPI :8002)   │
│ (Next.js:3000)│          │   唯一后端服务（编排层）            │
└──────────────┘           │   ├── import thermanexus（纯库）    │
                           │   ├── import thermasim（纯库）      │
                           │   └── import contracts             │
                           └───────────────────────────────────┘
```

1. **依赖方向反转**：orchestration 从「thermanexus 内部子包」变为顶级包，直接
   import 两个平台库；thermanexus 与 thermasim 之间仍**零互 import**——依赖规则
   从「只通过 HTTP + contracts 通信」改为「由 orchestration 进程内组合」
2. **端口**：只有 orchestration:8002 和 frontend:3000；thermanexus/thermasim
   无 HTTP 面
3. **依赖瘦身**：`fastapi`/`uvicorn`/`httpx` 从根 pyproject `[project].dependencies`
   移入 `[project.optional-dependencies]` web 组，由 orchestration 消费；thermanexus/
   thermasim 核心（除 api/）对三者零 import（subagent 审查实证），纯库化后只剩
   计算依赖（Pyomo/HiGHS/PyTorch/NumPy/…）
4. **import 解析**：顶级 `orchestration/` 依赖 cwd / pytest `pythonpath=["."]`
   隐式解析（与现包同机制，subagent 审查实证），不新增 packages 声明
5. **CLAUDE.md 依赖图重写**：orchestration 成为顶层节点；规则更新

## orchestration 包结构

```
orchestration/
├── core/                  # 编排核心（零 HTTP，协议注入——延续现有设计哲学）
│   ├── assemble.py        # ← 现 thermanexus/orchestration/assemble.py（原样迁移）
│   ├── closed_loop.py     # ← 现 mpc_closed_loop.py（SimulatorBackend 协议保留）
│   ├── pipeline.py        # 新增：阶段编排（投资→运行→物化→闭环→敏感性/Pareto）
│   └── diagnostics.py     # 新增：无解诊断（自 optimize 路由提升为正式能力）
├── backends/
│   └── thermasim.py       # 新增：in-process SimulatorBackend 实现（直接驱动 engine）
├── api/                   # 薄 HTTP 壳
│   ├── main.py            # FastAPI app（lifespan 加载 ONNX + CORS + 路由注册 + /health）
│   ├── schemas.py         # ← thermanexus/api/schemas.py（camelCase）+ thermasim 生成参数
│   └── routes/            # ← thermanexus/api/routes/* + simulate/generate 端点
└── tests/                 # ← tests/test_api*、tests/test_api/、tests/test_thermasim/test_api_*、tests/test_orchestration/
```

- core 零 HTTP + api 薄壳：闭环/装配/pipeline 可脱离 HTTP 独立测试（fake backend），
  答辩叙事「决策逻辑在 core，HTTP 是外壳」
- `orchestration/__init__.py` 公开导出与现 thermanexus/orchestration 保持一致
  （core 的公开 API），api 不进 `__init__`（薄壳不参与核心接口）
- **core 现有依赖**（subagent 审查实证）：assemble.py → contracts +
  `thermanexus.forge.derived_writer`；closed_loop.py → contracts +
  `thermanexus.control.mpc`（无 data.*）——顶级化后依赖方向合法，import 原样

## 端点搬迁清单

**14 组路由平移**（thermanexus/api/routes/ → orchestration/api/routes/）：

compare、compose、diagnostics、forge、hydraulic、llm、mpc、network、operation、
optimize、pareto、scenario、sensitivity、validate（含 `_paths.py` 共享路径助手）

**thermasim 端点并入**：`/simulate/init`、`/simulate/step`、`/scenario/generate`、`/health`

**约束**：

- URL 路径**全部保持原样**（`/scenario`、`/optimize`、`/mpc/run`、`/simulate/init`、
  `/hydraulic/stream`…）——frontend 端点级零改动，只需改 BASE
- 保留 main.py 的注册顺序：compose/forge 先于 scenario 的参数化路由
  （`/scenario/compose`、`/scenario/forge` 优先于 `/scenario/{scenario_id}`）
- 保留 lifespan 语义：ONNX session 加载（缺失不阻塞，LP fallback）+ 关闭释放；
  CORS 允许 localhost:3000
- `thermanexus/api/`、`thermasim/api/` 在全部路由/测试迁出后删除
- `/hydraulic/stream` 是 **POST + NDJSON StreamingResponse**（同步生成器路由，LP
  在线程池执行，非 SSE）——迁移保持同步 def + StreamingResponse 语义

## Pipeline + 无解诊断

**`core/pipeline.py`** —— 阶段编排，每阶段为独立函数（分步端点内部复用同实现）：

```
pipeline.run(scenario_id, stages) →
  ① investment  投资 LP（聚类典型日 + 求解）→ results/investment_{id}.json
  ② operation   运行 LP（全时序，消费投资解）→ results/operation_{id}.json
  ③ materialize derived 四 JSON 物化
  ④ closed_loop MPC 闭环仿真（开关）→ 轨迹 + 观测
  ⑤ sensitivity / pareto（可选开关）
  每阶段产物落盘 data/derived/{id}/results/；任一阶段无解 → ⑥
  ⑥ diagnose_infeasible  无解诊断（冲突线索 + 可操作建议）
```

- **`/pipeline/run`**（POST）：`{scenario_id, stages: {closed_loop?, sensitivity?,
  pareto?}, params}` → asyncio 后台任务（LP 求解段 `to_thread`）→ 返回 `run_id`
- **`/pipeline/status/{run_id}`**：轮询每阶段状态 + 产物路径
  （投资 LP <20s + 运行 LP 30-120s + 可选 MPC 闭环，同步等待不现实）
- **`core/diagnostics.py`**：把现有「投资 LP 无解诊断」（commit 436056d 雏形）提升为
  正式能力——HiGHS 无解时输出冲突约束类型 + 可操作建议（如「碳排上限与投资预算
  冲突，建议提高碳预算或引入绿电」）；Pipeline 的异常分支即调用它

## thermasim in-process 集成

- **`backends/thermasim.py`** 实现现有 `SimulatorBackend` 协议：`init()` → 进程内
  构建 `SimulationEngine`（city/scenario/weather_profile），`step()` →
  `engine.step()`（同步段 `await asyncio.to_thread`）——与现 HTTP 版行为语义一致，
  去掉网络往返
- **engine 会话管理**：进程内**单槽全局**引擎（对应现 `app.state.sim_engine`
  语义，last-init-wins）。注意：`/simulate/step` 请求体无 scenario_id、frontend
  `initSimulation()` 连 city/scenario_id 都不传（subagent 审查实证）——故不做
  `{scenario_id: engine}` 注册表，保持单槽，端点契约零改动
- **协议保留**：`SimulatorBackend` 协议不动，闭环测试继续用 fake backend——
  in-process 实现与未来换 HTTP 实现只是 backends/ 下的一个文件
- **schema 归属**：`Observation`/`ControlCommand` 仍在 contracts（共享）；
  `GenerationParams` 等生成参数（现 thermasim/api/schemas.py）搬入
  `orchestration/api/schemas.py`
- **/simulate/init 的 deprecated 分支**：现 `thermasim/api/scenario_paths.py` 路径
  helper 随迁并入 `backends/thermasim.py`，deprecated 分支契约保留
- **thermasim 纯库化**：`thermasim/api/` 删除，engine/generation/data 等核心模块
  原样保留

## 工具链收尾

- **pyproject**：`fastapi`/`uvicorn`/`httpx` 移入 `[project.optional-dependencies]`
  web 组（不新增包声明——顶级包靠 cwd 解析）；`testpaths` 加 `orchestration/tests`、
  `addopts --cov` 加 `orchestration`、`[tool.coverage.run] source` 加
  `orchestration`；版本 bump
- **frontend**：`next.config.ts` 单代理 `/api → http://localhost:8002`（删
  `/api/sim` 分流）；`lib/api.ts` 合并 `BASE_THERMANEXUS`/`BASE_THERMASIM` 为单一
  orchestration BASE，**`DIRECT_API` 保留**但改指 :8002——compare/validate/pareto/
  diagnostics 等 heavy 端点绕 Next dev 代理直连（规避代理 30s 硬超时，subagent
  审查 R5）；`types/scenario.ts` 同步对象改为 `orchestration/api/schemas.py`，
  并顺带修正其头部 stale 注释（现写的是不存在的 thermanexus/config/models.py）
- **scripts/start_dev.sh**：单后端 8002 + frontend 3000
- **CLAUDE.md**：依赖图重写 + 规则更新（orchestration 顶层节点；「thermanexus↔
  thermasim 仅 HTTP 通信」→「orchestration 进程内组合」）+ troubleshooting
  端口/端点表更新；Dev Commands 的 ruff/mypy/pdoc 命令均加 `orchestration/`
  （mypy `exclude = ^tests/` 需同时涵盖 `orchestration/tests/`）
- **端口/端点改造面**（subagent 审查 R4）：除 CLAUDE.md/start_dev.sh 外还有
  README.md、frontend/README.md、docs/demo/demo-script.md（答辩 demo 脚本）、
  docs/tutorial/P8-project-toolchain.md、docs/design/architecture/infrastructure.md、
  docs/MODULE-BOUNDARIES.md、frontend/lib/CLAUDE.md
- **LLM 端点随迁**：`LLM_API_KEY`/`LLM_API_BASE` 环境变量文档随迁
  （llm.py 现为 placeholder，无 httpx，凭据在 env）
- **测试迁移**：`tests/test_api*.py`、`tests/test_api/`、`tests/test_thermasim/
  test_api_*`、`tests/test_orchestration/` 移入 `orchestration/tests/`
  （import 改 `orchestration.api…`）；另有三个易漏项（subagent 审查 F3）：
  `tests/test_thermasim_client.py`（import thermanexus.api.thermasim_client）、
  `tests/test_scenario_builder.py`（3 处 import
  `thermanexus.api.routes.optimize.run_full_optimize_pipeline`，拆分或整迁）、
  `thermanexus/api/thermasim_client.py` 自身（ThermasimBackend HTTP 实现删除，
  顶层 `init_simulation`/`step_simulation` 函数并入 backends/thermasim.py 或
  随路由改写）；全绿后删原目录

## 实施里程碑（worktree 分支，逐步可验证）

| 里程碑 | 内容 | 验证 |
|---|---|---|
| **M1 骨架 + core 迁移** | 顶级 `orchestration/` 包 + `core/`（assemble/closed_loop 移入）+ `backends/thermasim.py`（in-process）+ 测试迁移 | orchestration 测试全绿；闭环 fake 测试通过 |
| **M2 端点全量搬迁** | 14 组路由 + thermasim 4 端点 + schemas 并入；mpc 路由 `simulation` 双模式保留——`ThermasimBackend`（HTTP）替换为 in-process backend，`ThermasimUnavailableError` 随 thermasim_client.py 消失、路由层 503 映射改写为 in-process 异常；删 `thermanexus/api/`、`thermasim/api/` | 全部 api 测试迁绿；`uvicorn orchestration.api.main:app` 冒烟；端点路径不变 |
| **M3 Pipeline** | `core/pipeline.py` + `/pipeline/run` + `/pipeline/status` + `core/diagnostics.py` | pipeline 单测 + xian 场景端到端 |
| **M4 接入收尾** | frontend 单 BASE + next.config 单代理 + start_dev.sh + pyproject + CLAUDE.md | ruff + mypy --strict + pytest --cov-fail-under=80 + tsc + 浏览器端到端 smoke |

每个里程碑独立可验证、可单独合并回 main。

## 验证标准

- M1：orchestration 测试全绿（含 fake backend 闭环、装配、物化）
- M2：全部 api 测试迁绿 + uvicorn 冒烟 + 全部端点路径不变
- M3：pipeline 单测 + xian 端到端（投资→运行→物化→闭环，含可选开关）
- M4：ruff / mypy --strict / pytest --cov-fail-under=80 / tsc 全绿 +
  浏览器端到端 smoke（frontend 只连 :8002）
- 终态确认：thermanexus/thermasim 无 `api/` 目录、无端口配置残留

## 与 S1 的关系

- 基于当前 main（46ef0c6）开重构 worktree（如 `feat/orchestration-top-level`）
- 冲突集中在 M2（删 `thermanexus/api/` 触及 fix/wp-6 类分支改动）；S1 fix 分支
  合并回 main 时，重构 worktree 做 rebase，由 git 处理
