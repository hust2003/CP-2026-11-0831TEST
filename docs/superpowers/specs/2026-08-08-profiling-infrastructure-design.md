# Profiling 基础设施设计——thermanexus 埋点 hook + orchestration 消费方

> 日期：2026-08-08（brainstorming 定稿）
> 前置：S4 收口后 xian-001 升级 54-zone、S9 批量重跑前需要性能预算；三个临时 profiling 脚本（`scripts/profile_s2_investment_lp.py`、`scripts/profile_highs_direct.py`、`scripts/regression_s1_four_city.py`）需固化。
> 场景状态待定：xian-001 实际为 13-zone 且 B3 标志丢失（与 HANDOFF 矛盾）——profiling 以 `--scenario` 参数化，不绑定 xian-001；场景修复作为独立任务另议。

## 1. 目标

长期可复用的性能测量基础设施：

- 覆盖**全链路**：投资 LP（pipeline → build → objective → 定径固定点迭代各次 LP）、运行 LP（全季调度）、HiGHS 参数扫掠（presolve/threads/simplex_strategy/solver）、MPC 推理（NN/LP/fallback）
- **侵入式 hook**：在 thermanexus 关键路径埋零开销计时点，生产路径不受影响
- **双落点**：hook 原语在 `thermanexus/`（零依赖），消费方在 `orchestration/core/profiling/`（依赖方向合法）
- **输出**：CLI + JSON 落盘（`data/derived/profiling/*.json`）+ Markdown 报告（`docs/demo/profiling-*.md`）
- 复用场景：S9 54-zone 批量重跑时间预算、O7 运行 LP 性能摸底、回归检测（场景升级后性能对比）
- 2026-08-08 subagent 审查（approve-with-changes）：F1-F12 修正已整合，见 §3.1/§3.2/§3.4/§6 变更注记

## 2. 架构

```
thermanexus/profiling.py          ← hook 原语（零依赖，纯 stdlib）
  │  ProfilingRegistry（全局单例）
  │    · enabled 开关（默认 False → timed() 为 pass-through，零开销）
  │    · timed(name) 上下文管理器（嵌套自动缩进/父子关系）
  │    · snapshot() → 嵌套树 dict；reset()
  │
  ├─ 埋点（thermanexus 内部，每处一行 `with profiling.timed(...)`）：
  │    data/pipeline.py    run_scenario_pipeline 各阶段
  │    optimization/_base_model.py  _build_base_model 各子块 + 约束工厂注册包装
  │    optimization/solver.py      定径固定点迭代各次 LP + solve()
  │    control/mpc.py              step/_step_nn/_step_lp/_fallback_dispatch
  │
  └─ 消费方（orchestration/core/profiling/，import thermanexus 合法）：
       __init__.py        公共 API 导出
       __main__.py        python -m orchestration.core.profiling <subcommand>
       runner.py          run：跑场景全链路采集 registry 快照
       sweep.py           sweep：HiGHS 参数扫掠（highspy 直连）
       report.py          report：JSON → Markdown 报告
```

### 2.1 hook 原语语义

```python
# thermanexus/profiling.py —— 零依赖（仅 stdlib），不 import 任何包内模块
class ProfilingRegistry:
    def __init__(self): self._enabled = False; self._stack = []; self._tree = {}
    def enable(self): self._enabled = True
    def disable(self): self._enabled = False
    def timed(self, name) -> ContextManager   # enabled 时记录 (name, t_start, t_end) 入栈树
    def snapshot(self) -> dict                # {name: {"elapsed_s": x, "children": {...}}}
    def reset(self)
profiling = ProfilingRegistry()  # 全局单例
```

- 嵌套调用自动成为父子（栈结构）；异常时 `finally` 仍记录；不吞异常
- disabled 时 `timed()` 返回 `nullcontext()`，单次判断开销
- 同一 name 多次出现 → snapshot 聚合 `{"count": n, "elapsed_s": 累计, "children": ...}`（定径迭代多次 LP 自然聚合）
- **并发语义：进程内测量为单线程**（求解路径本身单线程，HiGHS IPM 多线程在求解器内部、不回调 Python）。并行 = 多进程/sbatch 数组，registry 不做 thread-local，进程隔离天然安全。

### 2.2 埋点清单（约 15 处，每处一行）

| 位置 | 埋点名 |
|---|---|
| `data/pipeline.py::run_scenario_pipeline` | `pipeline.total`、`pipeline.load`、`pipeline.weather`、`pipeline.demand`、`pipeline.peak`、`pipeline.cluster`、`pipeline.slice`、`pipeline.assemble` |
| `_base_model.py::_build_base_model` | `build.model`（整体）、`build.constraints`（工厂循环总，dispatch 内） |
| `optimization/solver.py::solve`（objective 构建处） | `build.objective`（D31：目标函数在 solve 内由 build_cost_objective 构建，**不在** _build_base_model——审查 F2） |
| `constraints/_registry.py::register` 包装 | `build.constraint.{name}`（每工厂自动带名，零散改；`functools.wraps` 保签名——审查 F8） |
| `solver.py::solve` + `_solve_pipe_cost_fixed_point` | `solve.lp.{i}`（外层迭代循环计数命名——审查 F3/R9）、`solve.total`；迭代内子求解（高一档重试/回退 last_good/松弛兜底）计入当前迭代名 `solve.lp.{i}.retry` / `.fallback`（审查 F3） |
| `control/mpc.py` | `mpc.step_nn`、`mpc.step_lp`、`mpc.fallback`、`mpc.total` |

约束工厂经 `register` 装饰器**自动埋点**（包装 factory 函数），不手改 20 个工厂文件。

## 3. CLI 接口

```
uv run python -m orchestration.core.profiling run --scenario xian-54-001 \
    --threads 8 [--with-operation] [--with-mpc] [--repeat N] [--timeout 900] \
    [--out data/derived/profiling/xian-54-001.json]

uv run python -m orchestration.core.profiling sweep --lp xian_inv.lp \
    --presolve on,off --threads 1,8 --simplex-strategy 0,4 --solver simplex,ipm \
    [--out data/derived/profiling/sweep-xian-54-001.json]

uv run python -m orchestration.core.profiling report --json <file> [--out docs/demo/profiling-xian-54-001.md]
```

### runner（run）

1. `run_scenario_pipeline`（数据阶段，registry 已 enable）
2. `build_investment_model`（objective 由 solve 内部构建，runner 不再单独调 `build_cost_objective`——审查 F2）
3. `solver_mod.solve(...)` 正式求解路径（`_solve_pipe_cost_fixed_point` 内每次 LP 自动埋点）
4. `--with-operation`：追加运行 LP 全季链路。**生产代码小改动**：`orchestration/core/planning.py::run_operation_pipeline(scenario_id)` 增加可选参数 `capacities: dict | None = None`（默认 None 保持现行为，API 路由不受影响）——传入时跳过内部投资 LP 求解，直接进入 operation 段（审查 F1 定夺：改签名）。runner 复用该函数传内存 capacities，`--with-operation` 默认即去重（投资 LP 只跑一遍）。**注意**：run_operation_pipeline 内部仍会重做 scenario/weather/demand 数据加载（planning.py:510-560）——该段时间计入 operation 段计时，报告注记（审查 F10）。`--skip-investment` 由 `capacities` 参数天然实现（传 capacities 即跳过投资段），不复用旧语义。
5. `--with-mpc`：MPC 闭环推理。前置条件（审查 F5）：`run_mpc_closed_loop_pipeline` 为 async 且需 SimulatorBackend（ThermasimBackend + engine）与 ONNX 模型（`THERMANEXUS_MODEL_DIR`）。runner 需定义：async 驱动方式（`asyncio.run`）、backend 构造（复用 orchestration/backends/ 现有实现）、NN 模型缺失时明确报错或回退 LP 模式（默认报错并提示 `--no-mpc` 或设模型目录）。
6. `--repeat N`（默认 10）：**每轮 reset → 跑 MPC 推理 → snapshot**，p50/p95 由 runner 对逐轮快照计算（审查 F6/R6）；投资/运行 LP 段单次测量不循环。
7. 落盘 JSON：`{scenario, scenario_caliber(zone数), threads, started_at, tree: snapshot, meta: {...}}`

### sweep

`--lp` 指定 .lp 文件；未给 `--lp` 时用 `--scenario`（默认 `virtual-small-001`，小场景秒级——审查 F4/R4）构建并 dump 写盘一次。构建路径与 runner 相同（pipeline → build → iter0 松弛形态 `_apply_pipe_segments(seg_vars, None)`）。**注记**：此处触碰 thermanexus 私有 API（`_apply_pipe_segments`、`_pipe_sos2_segment_{p}`）——按约定跨包仅 profiling 使用，spec 冻结（审查 F11）。每参数组合 highspy 直连求解 → 落盘每组合 `{params, elapsed_s, status, obj, iterations}`（numpy 标量显式 `float()` 后再 `json.dump`——审查 F6）→ Markdown 表格。单组合失败记录 status 并继续。

### report

读 JSON → Markdown 分层表格（树形缩进 + 每节点 elapsed_s/count/占比）→ 顶部摘要（总耗时、最慢 5 节点、threads/场景口径注记）。**生成物处置（审查 F9）**：报告默认输出到 `data/derived/profiling/`（已 gitignore），`--out` 指向 `docs/` 时由用户显式指定（报告进入版本库前人工确认）。

## 4. 并行计算

- **HiGHS 线程**：`--threads` 透传（8 为 IPM 收益饱和点，S4 实测；sweep 扫 1/8 对照）
- **批量并行**：`--out` 独立落盘 → CLI 天然可被 sbatch 数组作业调用。新增 `scripts/sbatch_profile.sbatch` 模板（数组按场景/参数组合拆分，复用 mix_batch.sbatch 模式），`uv run` 时须 PYTHONPATH=.（worktree 裸 venv 教训）
- **长任务**（`--with-operation` 全季 ~3h）：文档 + sbatch 模板明确走 SLURM，禁止直接运行（CLAUDE.md 调度纪律）
- **测量精度口径**：并发作业互相干扰计时——批量并行用于**吞吐/预算估计**（如 S9 重跑前估总时长），**sweep 参数对照串行跑**出精确对比

## 5. 错误处理

- run 失败（infeasible/timeout）：registry 快照仍落盘（注明 status=infeasible/timeout），不丢测量
- sweep 单组合失败：记录该组合 status，继续下一组合
- CLI 参数校验：scenario 必须存在；`--lp` 与 `--scenario` 互斥

## 6. 测试

- `tests/test_profiling.py`（thermanexus 侧，遵循 tests/ 约定）：registry 语义（enable/disabled、嵌套父子、异常仍记录、同名聚合、reset）；register 包装后工厂注册与计时生效（验证 `functools.wraps` 保签名、无身份断言破坏——审查 F8）
- `orchestration/tests/test_profiling_runner.py`（orchestration 侧，遵循 orchestration/tests/ 约定——审查 F12）：runner 对 virtual-small-001（秒级小场景）跑通并落盘合法 JSON；report 从 fixture JSON 生成 Markdown 含摘要与最慢节点；sweep 对 fixture .lp 跑 2 组合输出正确结构；**错误分支覆盖**（infeasible/timeout 仍落盘、sweep 单组合失败继续——审查 F7，保证新模块计入 `--cov-fail-under=80` 后总覆盖率不劣化）
- `orchestration/tests/test_planning_capacities.py`：run_operation_pipeline 新增可选 capacities 参数的单元测试（默认 None 行为不变、传 capacities 跳过投资段）
- 埋点 pass-through 不改变生产行为——现有 1950 测试全量回归验证（`pytest --cov-fail-under=80`）

## 7. 临时脚本处置与版本

- `scripts/profile_s2_investment_lp.py` → 逻辑并入 `runner.py`，脚本删除
- `scripts/profile_highs_direct.py` → 逻辑并入 `sweep.py`，脚本删除
- `scripts/regression_s1_four_city.py` → **保留不动**（S1 T7 验收脚本，非 profiling 基础设施）
- **生产代码变更（审查 F1）**：`orchestration/core/planning.py::run_operation_pipeline` 增加可选 `capacities` 参数（默认 None，API 路由不变）——列入本 spec 范围与验收
- 版本 0.1.35 → **0.1.36**（pyproject.toml + uv.lock + frontend/package.json + package-lock 四处）
- README 或 orchestration/CLAUDE.md 增补 profiling 用法一节（简短）

## 8. 验收标准

1. `pytest tests/test_profiling.py orchestration/tests/test_profiling_runner.py orchestration/tests/test_planning_capacities.py` 全绿；全量回归 `pytest --cov-fail-under=80` 不劣于现状
2. `run --scenario virtual-small-001` 出 JSON + report Markdown，含分阶段耗时与最慢节点
3. `sweep` 对投资 LP .lp 文件扫 presolve on/off + threads 1/8 出对照表
4. 生产路径（不启用 registry）零行为变化：现有测试通过即证
5. `run_operation_pipeline` 可选 capacities 参数：默认 None 行为不变（API 测试全绿）、传 capacities 跳过投资段
6. 三个临时脚本按 §7 处置，git status 无残留
