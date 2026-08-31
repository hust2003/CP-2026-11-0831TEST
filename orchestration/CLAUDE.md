# CLAUDE.md — orchestration/

顶级编排层——**唯一后端服务（:8002）**。依赖 thermanexus + thermasim + contracts，
进程内组合（零 HTTP）。本文件是 agent 开发 orchestration/ 模块时的唯一上下文入口
（本包不设二级 CLAUDE.md——维护成本优先）。

## 依赖规则

```
orchestration/ 只依赖:
  - thermanexus/   (库：config, physics, optimization, control, data, forge, analysis)
  - thermasim/     (仿真纯库——进程内驱动，零 HTTP)
  - contracts/     (共享 Pydantic schemas)
  - FastAPI + uvicorn   (仅 api/ 层)
  - 标准库

orchestration/ 禁止:
  - import frontend/
  - core/ 与 backends/ 导入 orchestration.api    (依赖方向：api → core/backends)
  - core/ 引入任何 HTTP/web 依赖                  (SimulatorBackend 是协议，实现注入)
```

**分层**：

```
orchestration/
├── core/      ← 决策逻辑：planning 流程、pipeline 阶段、持久化、资源队列、
│                workflow DSL、装配、闭环、诊断（零 HTTP）
├── backends/  ← SimulatorBackend 实现（in-process thermasim 引擎；单槽全局）
├── api/       ← 薄 HTTP 壳（main.py + routes/* + schemas.py）
└── workflows/ ← YAML 工作流定义（default-pipeline / investment-only / full-analysis）
```

## 模块清单

### core/（零 HTTP，被 api 路由与 pipeline 共用）

| 模块 | 职责 | 关键符号 |
|------|------|---------|
| `core/planning.py` | **向后兼容 shim**——实现已迁移 `core/flows/`，本模块 re-export 全部符号保证 40+ 消费者零改动 | 全部 flows 符号 |
| `core/flows/` | 按域拆分的流程函数子包（见下表） | `run_full_optimize_pipeline`、`run_operation_pipeline` 等 |
| `core/pipeline.py` | 显式阶段编排 + DAG 引擎（并行/条件/重试） | `run_pipeline`、`PipelineStages`、`StageResult`、`PipelineRun`、`empty_stages`、`STAGE_ORDER`、`stage_*`、`Stage`、`RunContext`、`StageContext`、`run_dag` |
| `core/persistence.py` | 运行状态持久化（JSON 事件溯源） | `save_run`、`load_run`、`load_runs`、`load_incomplete_runs`、`delete_run` |
| `core/resource_pool.py` | LP 求解并发控制 + 任务队列 | `LP_SOLVE_SEMAPHORE`、`acquire_lp_solve`、`release_lp_solve`、`enqueue_task`、`dequeue_task`、`register_stage` |
| `core/workflow.py` | YAML 配置驱动工作流 DSL | `load_workflow`、`build_stages`、`register_stage`、`WorkflowDef` |

#### core/flows/ 子包

| 模块 | 职责 | 关键符号 |
|------|------|---------|
| `flows/_shared.py` | 跨模块共享常量、 TypedDict、 helper | `OptimizePipelineResult`、`FullSeasonResult`、`_infer_conflict_hints`、`_extract_investment_outputs`、`_mpc_windows`、`_ensure_derived_with_solve`、`scenario_path` |
| `flows/optimize.py` | 投资优化流程 | `run_full_optimize_pipeline` |
| `flows/operation.py` | 运行 LP 流程 | `run_operation_pipeline` |
| `flows/sensitivity.py` | 敏感性扫描 | `run_sensitivity_sweep` |
| `flows/analysis.py` | 财务分析 | `run_financial_analysis_pipeline` |
| `flows/pareto.py` | Pareto 计算 | `run_pareto_pipeline` |
| `flows/mpc.py` | MPC 闭环 | `run_mpc_closed_loop_pipeline` |
| `flows/simulation.py` | 全季节仿真 | `run_full_season_simulation_pipeline` |
| `core/assemble.py` | 同源气象装配 + derived 物化（`assemble_closed_loop_inputs(window="cooling")`：全供暖年负荷 + 峰值制冷周 168h 最大和块偏移 + 冷却带 t_min/t_max，非制冷场景 ValueError 守卫） | `assemble_closed_loop_inputs`、`ensure_derived`、`materialize_derived`、`shifted_weather_profile`、`ClosedLoopInputs` |
| `core/closed_loop.py` | MPC 闭环循环（滚动时域 + 观测回喂） | `run_mpc_closed_loop`、`SimulatorBackend`（协议）、`ClosedLoopResult` |
| `core/weather.py` | 气象预报源协议（注入点，零 HTTP） | `WeatherForecastProvider` |
| `core/diagnostics.py` | 无解诊断与建议 | `InfeasibleDiagnosis`、`diagnose_infeasible`、`CONFLICT_HINT_KEYS` |

### backends/（SimulatorBackend 实现 / 预报源实现）

| 模块 | 职责 | 关键符号 |
|------|------|---------|
| `backends/thermasim.py` | in-process 仿真后端（零 HTTP） | `ThermasimBackend`、`build_engine`（三路径）、`SimulateEngineState`、`EngineNotInitializedError`、`reset_engine` |
| `backends/weather.py` | 气象预报实现（零 HTTP） | `OracleForecastProvider`、`BiasedForecastProvider` |
| `backends/thermasim_paths.py` | 场景 JSON 路径定位 | `scenario_path`（`THERMANEXUS_CONFIG_DIR` 可覆盖） |

### api/（薄壳，端点表见下）

`main.py`（app + lifespan ONNX + CORS + 路由注册）、`schemas.py`（camelCase，与
frontend/types/scenario.ts 手动同步）、`routes/*`（18 个路由文件）。

### experiments/（离线实验批量运行）

| 模块 | 职责 |
|------|------|
| `experiments/` | 离线实验批量运行（P0–P2 + P1-5 共 17 模块）；result/meta.json 落盘 `data/derived/experiments/`；统一入口 `__main__.py`（MODULES 注册）；依赖 thermanexus + contracts（+ 进程内 core/backends）；运行：`uv run python -m orchestration.experiments <name>` |

模块：baseline_compare、pareto_sweep、carbon_sweep、exergy_compare、
financial_compare、screening_compare、reuse_greenfield、collect_results、
clustering_compare、scaling_law_invest、sensitivity_sweep、mpc_mode_compare、
peak_design、run_r1_end_to_end、technology_screening、traditional_scheme、
pipe_cost_calibration。

## 端点表（api/，路径与原双后端一致）

| 方法 | 路径 | 实现 |
|------|------|------|
| GET | `/health` | main.py |
| GET/POST/PUT/DELETE | `/scenario`、`/scenario/{id}`（YAML 双格式） | routes/scenario.py |
| POST | `/scenario/compose`、GET `/scenario/compose/{job_id}` | routes/compose.py |
| POST | `/scenario/forge` | routes/forge.py |
| POST | `/scenario/generate`、`/simulate/init`、`/simulate/step` | routes/simulate.py（in-process 引擎） |
| POST | `/optimize`、`/operation`、`/pareto`、`/sensitivity` | routes/optimize.py 等（委托 core/planning） |
| POST | `/mpc/run` | routes/mpc.py（委托 run_mpc_closed_loop_pipeline） |
| POST | `/pipeline/run`、GET `/pipeline/status/{run_id}`、POST /pipeline/cancel/{run_id}、GET /pipeline/history/{scenario_id}、GET /pipeline/stream/{run_id}（SSE）、GET /pipeline/queue、GET /pipeline/workflows、POST /pipeline/run-workflow/{name} | routes/pipeline.py（后台任务 + 轮询 + 取消 + 历史 + SSE 流 + 队列 + 工作流 DSL） |
| POST | `/hydraulic`、`/hydraulic/stream`（NDJSON 流） | routes/hydraulic.py |
| POST | `/validate`、`/compare`、`/diagnostics` | routes/validate.py 等 |
| GET | `/network/{scenario_id}` | routes/network.py |
| POST | `/llm/chat` | routes/llm.py |

## Profiling（性能测量）

```bash
# 场景全链路（投资 LP；--with-operation 追加运行 LP，--with-mpc 追加 MPC 推理）
uv run python -m orchestration.core.profiling run --scenario xian-54-001 --threads 8
# HiGHS 参数扫掠（presolve/threads/simplex_strategy/solver 组合网格）
uv run python -m orchestration.core.profiling sweep --lp xian_inv.lp --presolve on,off --threads 1,8
# JSON → Markdown 报告
uv run python -m orchestration.core.profiling report --json data/derived/profiling/xian-54-001.json
```

- 埋点 hook 在 thermanexus/profiling.py（默认 disabled 零开销）；消费方在本包
- 批量并行走 `scripts/sbatch_profile.sbatch`（数组作业）；sweep 参数对照串行跑
- 长任务（--with-operation 全季）必须走 SLURM（CLAUDE.md 调度纪律）

## 关键约定

### flows/ 流程函数（原 planning.py，按域拆分）

- 统一签名：`(scenario_id, ...) -> dict`（TypedDict 标注），返回 dict 不抛业务异常
- 无解/超时/错误：`status != "ok"/"optimal"` + 挂 `diagnosis`（InfeasibleDiagnosis asdict）——路由 4xx 映射、pipeline 阶段透传都消费它
- 无解时**短路在 `_build_result_dict` 之前**（未加载解的模型上 `extract_dispatch` 会炸——T12 教训）
- 场景缺失抛 `FileNotFoundError`（core 禁 fastapi，不抛 HTTPException）
- `run_mpc_closed_loop_pipeline` 是 async；`backend` 参数可注入（协议，测试用 fake）
- `run_mpc_closed_loop_pipeline(window="cooling")`（0.1.42）：制冷段窗口——强制 mode="lp"（NN 预留）、初始 T_indoor 种子于 cooling_setpoint_c、投资容量注入 `MPCController(capacities=...)`；全季舒适度指标季节感知（修 wuhan 夏季 86112 个虚假违例）
- `core/planning.py` 保留为向后兼容 shim，新代码请直接 `from orchestration.core.flows import ...`

### pipeline.py 阶段 + DAG 引擎

- `STAGE_ORDER = (investment, operation, materialize, closed_loop, sensitivity, pareto)`
- 可选阶段（closed_loop/sensitivity/pareto）由 `PipelineStages` 开关控制，关闭 → `skipped`
- 任一阶段 `infeasible`/`failed` → 整体 `failed` + `error`，中止后续；阶段异常 → `StageResult(failed)` 记录（BLE001）
- 产物落盘 `data/derived/{id}/results/`：`investment_{id}.json`、`operation_{id}.json`、`closed_loop_{id}.json`、`sensitivity_{id}.json`、`pareto_{id}.json`
- 诊断透传：`result["diagnosis"]` 优先 → `{conflict}：{suggestion}`；缺失才 `diagnose_infeasible` fallback
- **DAG 引擎**：`Stage`（name, fn, depends_on, condition, retry, optional）+ `RunContext`（全局上下文）+ `StageContext`（阶段上下文，`.artifact()` 读上游产品）；`run_dag()` 拓扑执行（独立阶段并行、条件门控、重试、可选失败）。默认 DAG 由 `_build_default_dag` 从 `PipelineStages` 构建，保持线性向后兼容语义。自定义 DAG 可直接 `run_dag(stages, run)` 调用
- **取消机制**：协作式——`run_pipeline` 创建 `threading.Event` 注册到 `CANCEL_EVENTS`，`request_cancel(run_id)` 设置事件；`run_dag` 每轮并行前检查，已设置则将所有 pending 阶段标 `cancelled` 并中止。LP 求解在 `asyncio.to_thread` 中无法安全中断，不保证立即终止正在进行的求解
- **持久化**：`run_pipeline` 关键节点（开始 / 阶段完成 / 终态）调用 `save_run` 写 JSON 到 `data/derived/{scenario_id}/runs/{run_id}.json`；服务重启后 `load_incomplete_runs()` 可恢复。`_RUNS` 为内存缓存层，未命中时磁盘回退
- **SSE 推送**：`GET /pipeline/stream/{run_id}` 用 `StreamingResponse` + async generator 实时推送 `stage_update` / `run_finished` 事件，15s keepalive 心跳，替代轮询
- **资源管理**：`LP_SOLVE_SEMAPHORE`（默认 `max(1, cpu_count // 4)`）控制 LP 求解并发；`enqueue_task` / `dequeue_task` 任务队列（可选，`queue=True` 启用），daemon worker 线程消费
- **工作流 DSL**：`load_workflow(path)` + `build_stages(def)` 解析 YAML 为 `list[Stage]`；`register_stage(name, builder)` 注册自定义阶段；工作流 YAML 目录 `orchestration/workflows/`（`THERMANEXUS_WORKFLOWS_DIR` 可覆盖）

### closed_loop.py 协议

```python
class SimulatorBackend(Protocol):
    async def init(self, *, city: str, scenario_id: str, weather_profile: WeatherProfile) -> Observation: ...
    async def step(self, command: ControlCommand) -> Observation: ...
```

- 闭环不感知实现（in-process / 测试 fake / 未来 HTTP）；MPC LP 非 optimal → `RuntimeError`（不静默）
- 气象预报注入：`run_mpc_closed_loop_pipeline(..., weather_forecaster=...)`——
  None → 默认 OracleForecastProvider(inputs.weather)（同源同值）；真实 NWP
  httpx 实现 P2 延后（api/ 层）

### backends/thermasim.py 单槽引擎

- **单槽全局**、last-init-wins（对应旧 thermasim `app.state.sim_engine`）；不做注册表——`/simulate/step` 无 scenario_id（spec 审查 F1）
- **仅 simulate 路由与闭环流程写单槽**；validate 闭环用局部 engine 引用（避免并发篡改 MPC 槽位）
- `build_engine` 三路径：`city` → composer+derived 主路径；仅 `scenario_id` → deprecated；都无 → generation 兜底 2-zone
- `ThermasimBackend.init/step` 同步段经 `asyncio.to_thread` 卸载（不阻塞事件循环）
- 测试隔离：`reset_engine()`；`dt_min` 默认 60（小时级，与 LP/MPC 时间线一致）

### api/ 层

- 注册顺序：compose/forge/simulate 等字面路由先于 scenario 参数化路由（`/scenario/{id}` 不捕获 `/scenario/generate` 等）
- lifespan：ONNX 缺失不阻塞启动（LP fallback 可用）；CORS 仅 `http://localhost:3000`
- `/pipeline/status` 内存态：`_RUNS` dict，服务重启即失效（MVP）
- camelCase：response model 必须 `ConfigDict(alias_generator=to_camel, populate_by_name=True)`，与 `frontend/types/scenario.ts` 手动同步（改 Pydantic 先改 TS）
- 场景路径：`api/routes/_paths.py` re-export `thermanexus.data.paths`（`THERMANEXUS_CONFIG_DIR` 可覆盖）

## 测试约定

- 测试在 `orchestration/tests/`（pytest `testpaths` 已含；cov 计入 orchestration）
- 闭环测试用 `FakeBackend`；落盘类测试用 `THERMANEXUS_CONFIG_DIR` 指向 tmp_path
- 后台任务测试必须 `with TestClient(app)`（模块级 client 会让 create_task 永不执行——T15 教训）

## 环境变量

| 变量 | 默认 | 用途 |
|------|------|------|
| `THERMANEXUS_CONFIG_DIR` | `data/derived` | 场景根目录（测试隔离用） |
| `THERMANEXUS_WORKFLOWS_DIR` | `orchestration/workflows` | YAML 工作流目录 |
| `THERMANEXUS_MODEL_DIR` | `./models/` | ONNX 模型目录 |
| `LLM_API_KEY` / `LLM_API_BASE` | None | LLM 端点凭据（llm.py；LLM_MODEL 预留未读） |

## 上下文引用

- 全局约定 → [CLAUDE.md](../CLAUDE.md)（根）
- 核心计算库 → [thermanexus/CLAUDE.md](../thermanexus/CLAUDE.md)（二级见其子包）
- 设计 spec → [docs/superpowers/specs/2026-08-06-orchestration-top-level-design.md](../docs/superpowers/specs/2026-08-06-orchestration-top-level-design.md)
