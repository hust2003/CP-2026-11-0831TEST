# Profiling 基础设施实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 建立长期可复用的性能测量基础设施——thermanexus 零依赖埋点 hook + orchestration 消费方（run/sweep/report CLI），支撑 S9 批量重跑预算、O7 性能摸底与回归检测。

**Architecture:** `thermanexus/profiling.py` 提供零依赖 ProfilingRegistry（默认 disabled，timed() 为 nullcontext 零开销）；在 pipeline/_base_model/constraints-registry/solver/mpc 关键路径埋约 15 处；`orchestration/core/profiling/` 提供 run（场景全链路采集）、sweep（HiGHS 参数扫掠）、report（JSON→Markdown）三个 CLI 子命令。`run_operation_pipeline` 增加可选 capacities 参数支持 operation 链路去重。

**Tech Stack:** Python 3.14, Pyomo 6.10.1, highspy, pytest, argparse。

**Spec:** `docs/superpowers/specs/2026-08-08-profiling-infrastructure-design.md`（含 subagent 审查 F1-F12 修正）。

---

## 文件结构

| 文件 | 职责 | 动作 |
|---|---|---|
| `thermanexus/profiling.py` | ProfilingRegistry + timed/profile + 全局单例（零依赖） | Create |
| `thermanexus/data/pipeline.py` | run_scenario_pipeline 各阶段埋点 | Modify（~8 处 with 块 + 1 装饰器） |
| `thermanexus/optimization/constraints/_registry.py` | register 包装计时 + dispatch 整体计时 | Modify |
| `thermanexus/optimization/_base_model.py` | _build_base_model 装饰器埋点 | Modify（2 行） |
| `thermanexus/optimization/solver.py` | solve 装饰器 + build.objective + fixed-point solve.lp.{i}/retry/fallback/relax + threads 参数 | Modify（~8 处） |
| `thermanexus/control/mpc.py` | step/_step_nn/_step_lp/_fallback_dispatch 装饰器 | Modify（4 装饰器） |
| `orchestration/core/planning.py` | run_operation_pipeline 可选 capacities 参数 + 提取逻辑提为辅助函数 | Modify |
| `orchestration/core/profiling/__init__.py` | 公共 API 导出 | Create |
| `orchestration/core/profiling/__main__.py` | argparse CLI（run/sweep/report） | Create |
| `orchestration/core/profiling/runner.py` | run 子命令：场景全链路采集 + JSON 落盘 | Create |
| `orchestration/core/profiling/sweep.py` | sweep 子命令：.lp 写盘 + highspy 参数扫掠 | Create |
| `orchestration/core/profiling/report.py` | report 子命令：JSON → Markdown | Create |
| `tests/test_profiling.py` | registry 语义单测 | Create |
| `orchestration/tests/test_profiling_runner.py` | runner/sweep/report 测试（monkeypatch 不跑真 LP） | Create |
| `orchestration/tests/test_planning_capacities.py` | run_operation_pipeline capacities 参数单测 | Create |
| `scripts/sbatch_profile.sbatch` | 批量并行 profiling 模板 | Create |
| `scripts/profile_s2_investment_lp.py` | 逻辑并入 runner | Delete |
| `scripts/profile_highs_direct.py` | 逻辑并入 sweep | Delete |
| `pyproject.toml` + `uv.lock` + `frontend/package.json` + `frontend/package-lock.json` | 版本 0.1.35 → 0.1.36 | Modify |
| `orchestration/CLAUDE.md` | profiling 用法一节 | Modify |

---

## Task 1: thermanexus/profiling.py + registry 语义测试

**Files:**
- Create: `thermanexus/profiling.py`
- Test: `tests/test_profiling.py`

- [ ] **Step 1: 写失败测试**

```python
# tests/test_profiling.py
"""ProfilingRegistry 语义测试——零依赖 hook 原语。"""

from __future__ import annotations

import time

import pytest

from thermanexus.profiling import ProfilingRegistry


@pytest.fixture
def reg() -> ProfilingRegistry:
    return ProfilingRegistry()


def test_disabled_records_nothing(reg: ProfilingRegistry) -> None:
    with reg.timed("a"):
        time.sleep(0.001)
    assert reg.snapshot() == {}


def test_enable_records_elapsed(reg: ProfilingRegistry) -> None:
    reg.enable()
    with reg.timed("a"):
        time.sleep(0.01)
    snap = reg.snapshot()
    assert set(snap) == {"a"}
    assert snap["a"]["count"] == 1
    assert snap["a"]["elapsed_s"] >= 0.01
    assert snap["a"]["children"] == {}


def test_nesting_creates_parent_child(reg: ProfilingRegistry) -> None:
    reg.enable()
    with reg.timed("parent"):
        with reg.timed("child"):
            time.sleep(0.001)
    snap = reg.snapshot()
    assert "parent" in snap
    assert snap["parent"]["children"]["child"]["count"] == 1


def test_same_name_aggregates(reg: ProfilingRegistry) -> None:
    reg.enable()
    for _ in range(3):
        with reg.timed("a"):
            time.sleep(0.001)
    snap = reg.snapshot()
    assert snap["a"]["count"] == 3
    assert snap["a"]["elapsed_s"] >= 0.003


def test_exception_still_records(reg: ProfilingRegistry) -> None:
    reg.enable()
    with pytest.raises(RuntimeError):
        with reg.timed("a"):
            raise RuntimeError("boom")
    assert "a" in reg.snapshot()


def test_snapshot_returns_nested_dict(reg: ProfilingRegistry) -> None:
    reg.enable()
    with reg.timed("a"):
        with reg.timed("b"):
            time.sleep(0.001)
        with reg.timed("c"):
            time.sleep(0.001)
    snap = reg.snapshot()
    assert set(snap["a"]["children"]) == {"b", "c"}


def test_reset_clears(reg: ProfilingRegistry) -> None:
    reg.enable()
    with reg.timed("a"):
        pass
    reg.reset()
    assert reg.snapshot() == {}


def test_profile_decorator(reg: ProfilingRegistry) -> None:
    reg.enable()

    @reg.profile("fn")
    def fn(x: int) -> int:
        time.sleep(0.001)
        return x * 2

    assert fn(3) == 6
    assert reg.snapshot()["fn"]["count"] == 1


def test_profile_decorator_disabled(reg: ProfilingRegistry) -> None:
    @reg.profile("fn")
    def fn(x: int) -> int:
        return x

    assert fn(1) == 1
    assert reg.snapshot() == {}
```

- [ ] **Step 2: 跑测试验证失败**

Run: `uv run pytest tests/test_profiling.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'thermanexus.profiling'`

- [ ] **Step 3: 实现 profiling.py**

```python
"""零依赖性能测量 hook 原语。

仅使用标准库——不 import 任何包内模块（依赖规则：thermanexus 内部各层
均可安全引用）。默认 disabled：``timed()`` 返回 ``nullcontext()``，
生产路径单次判断开销。消费方在 orchestration/core/profiling/。
"""

from __future__ import annotations

import functools
import time
from collections.abc import Callable, ContextManager, Iterator
from contextlib import contextmanager, nullcontext
from typing import Any, TypeVar

F = TypeVar("F", bound=Callable[..., Any])

_Node = dict[str, Any]  # {"count": int, "elapsed_s": float, "children": dict}


class ProfilingRegistry:
    """嵌套计时注册表。

    语义：
    - ``timed(name)`` 上下文管理器——嵌套调用自动成为父子（栈结构）；
      异常时 finally 收尾仍记录；不吞异常。
    - 同一 name 在相同父节点下多次出现 → 聚合 count + 累计 elapsed_s。
    - 进程内测量为单线程——并行 = 多进程（sbatch 数组），不做 thread-local。
    """

    def __init__(self) -> None:
        self._enabled = False
        self._stack: list[_Node] = []
        self._tree: dict[str, _Node] = {}

    def enable(self) -> None:
        self._enabled = True

    def disable(self) -> None:
        self._enabled = False

    def reset(self) -> None:
        self._stack.clear()
        self._tree.clear()

    def timed(self, name: str) -> ContextManager[None]:
        if not self._enabled:
            return nullcontext()
        t0 = time.perf_counter()
        node = self._current_children().setdefault(
            name, {"count": 0, "elapsed_s": 0.0, "children": {}}
        )
        node["count"] += 1
        self._stack.append(node)

        @contextmanager  # type: ignore[no-redef]
        def _ctx() -> Iterator[None]:
            try:
                yield
            finally:
                node["elapsed_s"] += time.perf_counter() - t0
                self._stack.pop()

        return _ctx()

    def profile(self, name: str) -> Callable[[F], F]:
        """函数级装饰器埋点（内部用 timed）。"""

        def _deco(fn: F) -> F:
            @functools.wraps(fn)
            def _wrapper(*args: Any, **kwargs: Any) -> Any:
                with self.timed(name):
                    return fn(*args, **kwargs)

            return _wrapper  # type: ignore[return-value]

        return _deco

    def snapshot(self) -> dict[str, _Node]:
        """返回嵌套树：{name: {"count", "elapsed_s", "children"}}。"""
        return self._tree

    def _current_children(self) -> dict[str, _Node]:
        return self._stack[-1]["children"] if self._stack else self._tree


profiling = ProfilingRegistry()
```

（`@contextmanager` 已在 import 区引入。）

- [ ] **Step 4: 跑测试验证通过**

Run: `uv run pytest tests/test_profiling.py -v`
Expected: PASS（10 passed）

- [ ] **Step 5: Commit**

```bash
git add thermanexus/profiling.py tests/test_profiling.py
git commit -m "feat(profiling): ProfilingRegistry 零依赖 hook 原语——timed/profile/snapshot（TDD）"
```

---

## Task 2: register 包装 + dispatch 计时（约束工厂自动埋点）

**Files:**
- Modify: `thermanexus/optimization/constraints/_registry.py`
- Test: `tests/test_profiling.py`（追加）

- [ ] **Step 1: 写失败测试（追加到 test_profiling.py）**

```python
def test_register_wraps_with_timing(reg: ProfilingRegistry) -> None:
    from thermanexus.optimization.constraints._registry import (
        CONSTRAINT_REGISTRY,
        register,
    )

    reg.enable()
    calls: list[str] = []

    @register("test_profile_factory")
    def factory(model: Any, config: Any, model_input: Any) -> None:
        calls.append("called")

    try:
        with reg.timed("build.constraints"):
            CONSTRAINT_REGISTRY["test_profile_factory"](None, None, None)
        assert calls == ["called"]
        snap = reg.snapshot()
        assert "build.constraint.test_profile_factory" in snap["build.constraints"]["children"]
    finally:
        CONSTRAINT_REGISTRY.pop("test_profile_factory")


def test_register_wraps_preserves_signature() -> None:
    from thermanexus.optimization.constraints._registry import (
        CONSTRAINT_REGISTRY,
        register,
    )

    @register("test_profile_sig")
    def factory(model: Any, config: Any, model_input: Any) -> None:
        return None

    try:
        wrapped = CONSTRAINT_REGISTRY["test_profile_sig"]
        assert wrapped.__name__ == "factory"
        assert wrapped.__wrapped__ is not None
    finally:
        CONSTRAINT_REGISTRY.pop("test_profile_sig")


def test_dispatch_records_build_constraints(reg: ProfilingRegistry) -> None:
    from thermanexus.optimization.constraints._registry import dispatch

    reg.enable()
    with reg.timed("build.model"):
        dispatch(None, None, None, ["capacity"])  # type: ignore[arg-type]
    snap = reg.snapshot()
    assert "build.constraints" in snap["build.model"]["children"]
```

- [ ] **Step 2: 跑测试验证失败**

Run: `uv run pytest tests/test_profiling.py -v`
Expected: FAIL — 断言失败（无 build.constraint.* 节点）

- [ ] **Step 3: 实现包装**

修改 `thermanexus/optimization/constraints/_registry.py`：

```python
"""约束注册表——基于装饰器的注册 + 调度循环。"""

from collections.abc import Callable

import functools

from pyomo.environ import ConcreteModel

from contracts import Config, ModelInput
from thermanexus.profiling import profiling

# Each factory: (model, config, model_input) -> None
ConstraintFactory = Callable[[ConcreteModel, Config, ModelInput], None]

CONSTRAINT_REGISTRY: dict[str, ConstraintFactory] = {}


def register(name: str) -> Callable[[ConstraintFactory], ConstraintFactory]:
    """Decorator that registers a constraint factory under *name*.

    注册的工厂被包装为计时埋点（``build.constraint.{name}``）——disabled
    时 pass-through 零开销；``functools.wraps`` 保签名与元数据。
    """

    def _decorator(fn: ConstraintFactory) -> ConstraintFactory:
        if name in CONSTRAINT_REGISTRY:
            raise ValueError(
                f"Constraint factory {name!r} already registered"
            )

        @functools.wraps(fn)
        def _wrapped(
            model: ConcreteModel, config: Config, model_input: ModelInput
        ) -> None:
            with profiling.timed(f"build.constraint.{name}"):
                fn(model, config, model_input)

        CONSTRAINT_REGISTRY[name] = _wrapped
        return _wrapped

    return _decorator


def dispatch(
    model: ConcreteModel,
    config: Config,
    model_input: ModelInput,
    constraint_names: list[str],
) -> None:
    """Invoke constraint factories by name.

    （docstring 保留原文）
    """
    model._active_constraints = set(constraint_names)

    with profiling.timed("build.constraints"):
        for name in constraint_names:
            CONSTRAINT_REGISTRY[name](model, config, model_input)
```

（`dispatch` 其余 docstring 注释保留不动。）

- [ ] **Step 4: 跑测试验证通过**

Run: `uv run pytest tests/test_profiling.py -v`
Expected: PASS（13 passed）

- [ ] **Step 5: 回归约束工厂测试（register 返回值变化不影响）**

Run: `uv run pytest tests/test_constraints/ -x -q`
Expected: PASS（现有工厂测试全绿——确认包装未破坏注册语义）

- [ ] **Step 6: Commit**

```bash
git add thermanexus/optimization/constraints/_registry.py tests/test_profiling.py
git commit -m "feat(profiling): register 包装约束工厂计时 + dispatch 整体计时（functools.wraps 保签名）"
```

---

## Task 3: pipeline 埋点

**Files:**
- Modify: `thermanexus/data/pipeline.py`（run_scenario_pipeline 419-650）

- [ ] **Step 1: 实现埋点（装饰器 + with 块）**

在文件顶部 import 区（`from __future__ import annotations` 之后的其他 import 附近）加：

```python
from thermanexus.profiling import profiling
```

给 `run_scenario_pipeline` 加装饰器（函数定义 `def run_scenario_pipeline(` 上一行）：

```python
@profiling.profile("pipeline.total")
def run_scenario_pipeline(
```

在各阶段加 with 块（按现有行号位置，逐处包住）：

```python
    # 1. Load scenario
    path = Path(scenario_path) if scenario_path is not None else _default_scenario_path(scenario_id)
    if not path.exists():
        raise FileNotFoundError(f"Scenario '{scenario_id}' not found at {path}")
    with profiling.timed("pipeline.load"):
        scenario = ScenarioModel.model_validate(json.loads(path.read_text(encoding="utf-8")))
        techno_economic = load_techno_economic()
        config = scenario_to_config(scenario, techno_economic=techno_economic)
```

```python
    # 3. Load weather
    from thermanexus.data.weather import load_weather

    with profiling.timed("pipeline.weather"):
        weather = load_weather(
            lat=lat, lon=lon,
            year=year,
            season_start=config.temporal.heating_season.start,
            season_end=config.temporal.heating_season.end,
        )
```

```python
    # 4. Generate demand
    from thermanexus.data.demand import generate_demand_profiles

    with profiling.timed("pipeline.demand"):
        demand_dict = generate_demand_profiles(
            zones=config.spatial.zones,
            T_out=weather.T_out,
            I_solar=weather.GHI,
            T_indoor=config.comfort.T_max,
            # B5：南方场景夜间 setback（场景配置 → 需求生成侧，C7 不变）
            southern_setback=config.comfort.southern_setback,
        )
```

```python
    # 4b. 全季逐区峰值需求（注释原文保留）
    full_n_t = len(weather.T_out)
    with profiling.timed("pipeline.peak"):
        peak_demand_mw = np.array(
            [
                max(
                    (demand_dict.get((t, z.id), 0.0) for t in range(full_n_t)),
                    default=0.0,
                )
                / 1000.0
                for z in config.spatial.zones
            ],
            dtype=float,
        )
```

聚类+切片段（原 530-624 行的 if/else 块）：在 `else:` 分支内包两处——

```python
    else:
        from thermanexus.data.clustering import select_typical_days

        with profiling.timed("pipeline.cluster"):
            demand_2d = np.zeros((n_days, 24 * n_zones))
            for d in range(n_days):
                for z_idx, z in enumerate(config.spatial.zones):
                    for h in range(24):
                        t = d * 24 + h
                        demand_2d[d, z_idx * 24 + h] = demand_dict.get((t, z.id), 0.0)

            cluster_result = select_typical_days(demand_2d, n_clusters)
            medoid_indices, _ = cluster_result

        # Slice demand and weather to typical days
        with profiling.timed("pipeline.slice"):
            sliced_demand_dict = {}
            for day_idx in medoid_indices:
                for h in range(24):
                    old_t = day_idx * 24 + h
                    new_t = len(typical_timesteps)
                    typical_timesteps.append(old_t)
                    for z in config.spatial.zones:
                        v = demand_dict.get((old_t, z.id), 0.0)
                        sliced_demand_dict[(new_t, z.id)] = v

            typical_t_out = weather.T_out[np.array(typical_timesteps)]
            typical_ghi = weather.GHI[np.array(typical_timesteps)]
            typical_rh = weather.relative_humidity[np.array(typical_timesteps)]
            typical_wind = weather.wind_speed[np.array(typical_timesteps)]
            typical_ground = weather.ground_temp[np.array(typical_timesteps)]

            model_input_weather = WeatherData(
                timestamps=[weather.timestamps[t] for t in typical_timesteps],
                T_out=typical_t_out,
                GHI=typical_ghi,
                DNI=None,
                DHI=None,
                relative_humidity=typical_rh,
                wind_speed=typical_wind,
                ground_temp=typical_ground,
            )
```

（B3 夏季时段 `_extend_with_summer_periods` 调用块 591-623 保持原样不埋——它含在 slice 之后、assemble 之前，若需细分可后续追加。）

第 7 步 assemble（原 625-627 起）：

```python
    # 7. Assemble ModelInput + validate shapes
    with profiling.timed("pipeline.assemble"):
        model_input = assemble_model_input(
            config, model_input_weather, sliced_demand_dict, cluster_result,
            ...  # 原参数照抄
        )
```

（assemble_model_input 调用参数照抄原文——含 peak_demand_mw 等，不要改动参数列表。）

- [ ] **Step 2: 语法与导入验证**

Run: `uv run python -c "from thermanexus.data.pipeline import run_scenario_pipeline; print('ok')"`
Expected: `ok`

- [ ] **Step 3: 行为回归（disabled 零影响）**

Run: `uv run pytest tests/test_data/ -x -q`
Expected: PASS（现有 data 测试全绿，证明埋点 pass-through 未破坏行为）

- [ ] **Step 4: Commit**

```bash
git add thermanexus/data/pipeline.py
git commit -m "feat(profiling): run_scenario_pipeline 各阶段埋点（load/weather/demand/peak/cluster/slice/assemble）"
```

---

## Task 4: _base_model 埋点

**Files:**
- Modify: `thermanexus/optimization/_base_model.py`

- [ ] **Step 1: 实现埋点**

顶部 import 区加：

```python
from thermanexus.profiling import profiling
```

`_build_base_model` 定义处加装饰器：

```python
@profiling.profile("build.model")
def _build_base_model(
```

- [ ] **Step 2: 验证**

Run: `uv run pytest tests/test_base_model.py -x -q`
Expected: PASS

- [ ] **Step 3: Commit**

```bash
git add thermanexus/optimization/_base_model.py
git commit -m "feat(profiling): _build_base_model 装饰器埋点（build.model）"
```

---

## Task 5: solver 埋点 + threads 参数

**Files:**
- Modify: `thermanexus/optimization/solver.py`

- [ ] **Step 1: 写失败测试（threads 参数——追加到 tests/test_solver.py）**

先看现有 `tests/test_solver.py` 的人造数据 LP 测试模式，追加：

```python
def test_solve_accepts_threads_override() -> None:
    """threads 参数向后兼容：默认 None → _IPM_THREADS，显式传入则覆盖。"""
    import thermanexus.optimization.solver as solver_mod
    from thermanexus.optimization.solver import solve

    original = solver_mod._IPM_THREADS
    try:
        solver_mod._IPM_THREADS = 1  # 确保默认走 1
        # 用一个最小 LP 模型验证不抛异常
        import pyomo.environ as pyo

        m = pyo.ConcreteModel()
        m.x = pyo.Var(within=pyo.NonNegativeReals)
        m.c = pyo.Constraint(expr=m.x >= 1.0)
        m.o = pyo.Objective(expr=m.x, sense=pyo.minimize)
        r = solve(m, solver_timeout_s=60, threads=2)
        assert r.status == "optimal"
        assert abs(r.objective - 1.0) < 1e-6
    finally:
        solver_mod._IPM_THREADS = original
```

- [ ] **Step 2: 跑测试验证失败**

Run: `uv run pytest tests/test_solver.py::test_solve_accepts_threads_override -v`
Expected: FAIL — `TypeError: solve() got an unexpected keyword argument 'threads'`

- [ ] **Step 3: 实现埋点 + threads 参数**

顶部 import 区加：

```python
from thermanexus.profiling import profiling
```

`solve` 签名（701 行）改为：

```python
def solve(
    model: pyo.ConcreteModel,
    objective: str = "cost",
    solver_timeout_s: int = 600,
    cost_regularization: float = 0.0,
    solver_method: str = "ipm",
    threads: int | None = None,
) -> SolveResult:
```

（docstring 增补一行：`threads : int or None — HiGHS threads；None 用 _IPM_THREADS（默认 8）。profiling runner 覆盖用。`）

threads 使用处（779 行）：

```python
    if solver_method == "ipm":
        solver.options["threads"] = _IPM_THREADS if threads is None else threads
```

`solve` 定义处加装饰器：

```python
@profiling.profile("solve.total")
def solve(
```

objective 构建处（749-752）包 with 块：

```python
    if objective == "cost":
        with profiling.timed("build.objective"):
            build_cost_objective(model, cfg)
    elif objective == "emission":
        with profiling.timed("build.objective"):
            build_emission_objective(model, cfg)
```

（`cost_regularization` 分支内的表达式替换保留在 with 块外——仅在函数调用处包。）

`_solve_pipe_cost_fixed_point`（549）：主循环改计数变量（609 行）：

```python
    for i in range(_PIPE_FIXED_POINT_MAX_ITER):
        _apply_pipe_segments(seg_vars, prev)
        try:
            with profiling.timed(f"solve.lp.{i}"):
                result = solver.solve(
                    model, timelimit=solver_timeout_s, load_solutions=False
                )
        except Exception:
            return None
```

M1 回退链调用点包 with 块：

```python
            raised = {p: min(s + 1, max_seg) for p, s in prev.items()}
            with profiling.timed(f"solve.lp.{i}.retry"):
                result = _solve_with_segments(
                    model, solver, solver_timeout_s, seg_vars, raised
                )
```

```python
            if last_good is not None:
                with profiling.timed(f"solve.lp.{i}.fallback"):
                    result = _solve_with_segments(
                        model, solver, solver_timeout_s, seg_vars, last_good
                    )
```

兜底松弛重解（649-655）：

```python
            # 兜底：松弛重解（z 连续）——模型实际可行，绝不误报 infeasible
            _apply_pipe_segments(seg_vars, None)
            try:
                with profiling.timed(f"solve.lp.{i}.relax"):
                    result = solver.solve(
                        model, timelimit=solver_timeout_s, load_solutions=False
                    )
            except Exception:
                return None
```

- [ ] **Step 4: 跑测试验证通过**

Run: `uv run pytest tests/test_solver.py -x -q`
Expected: PASS（含新增 threads 测试）

- [ ] **Step 5: 回归求解路径测试**

Run: `uv run pytest tests/test_solver.py tests/test_investment.py tests/test_operation.py -x -q`
Expected: PASS（定径不动点路径未破坏——含 SOS2 的投资模型测试）

- [ ] **Step 6: Commit**

```bash
git add thermanexus/optimization/solver.py tests/test_solver.py
git commit -m "feat(profiling): solver 埋点（solve.total/build.objective/solve.lp.{i} 回退链）+ solve 加 threads 覆盖参数"
```

---

## Task 6: MPC 埋点

**Files:**
- Modify: `thermanexus/control/mpc.py`

- [ ] **Step 1: 实现埋点**

顶部 import 区加：

```python
from thermanexus.profiling import profiling
```

四个方法定义处加装饰器：

```python
    @profiling.profile("mpc.total")
    def step(
```

```python
    @profiling.profile("mpc.step_lp")
    def _step_lp(
```

```python
    @profiling.profile("mpc.step_nn")
    def _step_nn(
```

```python
    @profiling.profile("mpc.fallback")
    def _fallback_dispatch(
```

（`step` 调 `_step_nn`/`_step_lp`、`_step_lp` 调 `_fallback_dispatch`——装饰器嵌套自然成为父子节点。）

- [ ] **Step 2: 回归**

Run: `uv run pytest tests/test_mpc.py -x -q`
Expected: PASS

- [ ] **Step 3: Commit**

```bash
git add thermanexus/control/mpc.py
git commit -m "feat(profiling): MPC 埋点（mpc.total/step_nn/step_lp/fallback）"
```

---

## Task 7: run_operation_pipeline 可选 capacities 参数

**Files:**
- Modify: `orchestration/core/planning.py`
- Test: `orchestration/tests/test_planning_capacities.py`

- [ ] **Step 1: 写失败测试**

```python
# orchestration/tests/test_planning_capacities.py
"""run_operation_pipeline 可选 capacities 参数——跳过内部投资 LP 段。"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from orchestration.core.planning import run_operation_pipeline


@pytest.fixture
def small_scenario(tmp_path: Path) -> Path:
    """构造 1-zone 微型场景 JSON（复用 tests/fixtures 的简化结构）。"""
    from contracts import ScenarioModel, scenario_to_config

    scenario = {
        "meta": {"id": "prof-test", "name": "prof-test", "version": "1.0"},
        "spatial": {
            "zones": [
                {
                    "id": "0",
                    "name": "0",
                    "building_archetypes": [
                        {"type": "residential_light", "count": 100,
                         "total_floor_area_m2": 50000.0}
                    ],
                    "siting": {"solar_max_mw": 0.0, "water_source_available": False,
                               "waste_heat_max_mw": 0.0, "aquifer_available": False,
                               "borehole_available": False},
                    "existing_sources": {},
                    "high_temp_demand_fraction": 0.2,
                }
            ],
            "network": {
                "pipes": [],
                "pump_max_head_m": 50.0,
                "pump_efficiency": 0.72,
                "pipe_replacement_cost_CNY_per_m": None,
                "pipe_lifetime_years": 30,
                "pipe_pump_equivalent_hours": 3504.0,
            },
            "heat_source_sites": 0,
        },
        "temporal": {
            "heating_season": {"start": "2023-01-01", "end": "2023-01-02"},
            "n_typical_days": 1,
            "year": 2023,
        },
        "comfort": {"T_min": 18.0, "T_max": 22.0},
        "economic": {"electricity_price_profile": None},
        "network_params": {},
        "technologies": [],
        "optimization": {"pareto": False, "pareto_points": 10,
                         "solver_timeout_s": 60, "dispatch_variation_penalty": 0.0,
                         "uptime_slack_penalty_CNY_per_MWh": 1000.0,
                         "hydraulic_penalty_base_CNY": 1000000.0,
                         "existing_first": False, "include_summer_periods": False,
                         "absorption_cop": 1.0, "cooling_setpoint_c": 26.0},
        "demand_source": {"type": "physics"},
        "city_type": "northern_large",
        "legacy_network": None,
        "pricing": {},
        "substations": [],
        "reuse_scoring": {},
    }
    p = tmp_path / "prof-test" / "scenario.json"
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps(scenario), encoding="utf-8")
    return p


def test_default_none_keeps_internal_investment(tmp_path: Path) -> None:
    """默认 None：仍走内部投资 LP（调用方无法注入 → 现有行为）。"""
    with patch.dict("os.environ", {"THERMANEXUS_CONFIG_DIR": str(tmp_path)}):
        result = run_operation_pipeline("prof-test")
    assert result["status"] in ("ok", "optimal", "infeasible", "timeout", "error")


def test_capacities_skips_internal_investment(tmp_path: Path, small_scenario: Path) -> None:
    """传 capacities：跳过内部投资 LP 求解，直接进入 operation 段。"""
    capacities = {"gas_boiler": {"0": 5.0}}
    with patch.dict("os.environ", {"THERMANEXUS_CONFIG_DIR": str(tmp_path)}):
        with patch(
            "orchestration.core.planning.build_investment_model"
        ) as mock_build, patch(
            "orchestration.core.planning.solve"
        ) as mock_solve:
            result = run_operation_pipeline(
                "prof-test", capacities=capacities,
                storage_capacities={}, initial_soc={},
            )
    # 投资模型构建/求解被跳过
    mock_build.assert_not_called()
    mock_solve.assert_not_called()
    assert isinstance(result, dict)
```

注意：`planning.py` 内 `build_investment_model`/`solve` 是函数内局部 import（619-620 行）——patch 目标必须是局部 import 的模块路径。检查实际 import 形态后调整 patch 目标（若为 `from thermanexus.optimization.investment import build_investment_model` 局部 import，patch 目标为 `orchestration.core.planning.build_investment_model` 无效——需 patch `thermanexus.optimization.investment.build_investment_model`）。实现时以实际代码为准。

- [ ] **Step 2: 跑测试验证失败**

Run: `uv run pytest orchestration/tests/test_planning_capacities.py -v`
Expected: FAIL — `TypeError: run_operation_pipeline() got an unexpected keyword argument 'capacities'`

- [ ] **Step 3: 实现**

`run_operation_pipeline` 签名（468 行）改为：

```python
def run_operation_pipeline(
    scenario_id: str,
    capacities: dict[str, dict[str, float]] | None = None,
    storage_capacities: dict[str, dict[str, float]] | None = None,
    initial_soc: dict[str, dict[str, float]] | None = None,
    pipe_diameter_mm: dict[int, float] | None = None,
) -> dict[str, Any]:
```

docstring 增补：

```
    Parameters
    ----------
    scenario_id : str
        场景 id（``data/derived/{scenario_id}/scenario.json``）。
    capacities, storage_capacities, initial_soc, pipe_diameter_mm : dict or None
        投资 LP 输出（profiling runner 注入）。全 None → 内部先跑投资 LP
        再 operation（原行为）；capacities 非 None → 跳过内部投资 LP 段
        （投资定径管径亦由 pipe_diameter_mm 注入，None 时回退场景管径）。
```

投资 LP 段（619-690）改为条件执行：

```python
    if capacities is None:
        from thermanexus.optimization.investment import build_investment_model
        from thermanexus.optimization.solver import solve

        inv_model = build_investment_model(config, model_input_inv)
        inv_result = solve(inv_model)

        if inv_result.status not in ("ok", "optimal"):
            return {
                "scenario_id": scenario_id,
                "status": inv_result.status,
                # ... 原 infeasible 返回 dict 照抄
            }

        # Extract capacities {source: {zone: MW}}（原 657-690 段移入辅助函数）
        capacities, storage_capacities, initial_soc = _extract_investment_outputs(inv_model)
        pipe_diameter_mm = invested_pipe_diameters_mm(inv_model)
```

新增模块级辅助函数（放 `run_operation_pipeline` 之前）：

```python
def _extract_investment_outputs(
    inv_model: Any,
) -> tuple[
    dict[str, dict[str, float]],
    dict[str, dict[str, float]],
    dict[str, dict[str, float]],
]:
    """从投资 LP 模型提取 capacities / storage_capacities / initial_soc。"""
    capacities: dict[str, dict[str, float]] = {}
    for i in inv_model.I:
        zone_vals: dict[str, float] = {}
        for z in inv_model.Z:
            val = pyo.value(inv_model.x_new[i, z])
            if val is not None and val > 1e-3:
                zone_vals[str(z)] = float(val)
        if zone_vals:
            capacities[str(i)] = zone_vals

    storage_capacities: dict[str, dict[str, float]] = {}
    initial_soc: dict[str, dict[str, float]] = {}
    for s in inv_model.S:
        sc_zone: dict[str, float] = {}
        soc_zone: dict[str, float] = {}
        for z in inv_model.Z:
            val = pyo.value(inv_model.x_new_storage[s, z], exception=False)
            if val is not None and val > 1e-3:
                sc_zone[str(z)] = float(val)
            soc_val = pyo.value(
                inv_model.x_soc[inv_model.T.first(), s, z], exception=False
            )
            if soc_val is not None:
                soc_zone[str(z)] = float(soc_val)
        if sc_zone:
            storage_capacities[str(s)] = sc_zone
        if soc_zone:
            initial_soc[str(s)] = soc_zone
    return capacities, storage_capacities, initial_soc
```

原 657-695 的提取代码删除，改为调用辅助函数；`src_ids/sto_ids/z_ids_model` 从 `inv_model` 提取的段保留在 capacities 分支内（`src_ids = [str(i) for i in inv_model.I]` 等 3 行也移入 `if capacities is None` 分支或改为从 capacities/storage 键推导——**实现时以保持 operation 段行为不变为准**，若 src_ids 在 capacities 注入时无从获得，则从 `capacities` 键推导 `src_ids = list(capacities)`、`sto_ids = list(storage_capacities)`）。

operation 段（728-733）改为：

```python
    op_diams = pipe_diameter_mm or invested_pipe_diameters_mm(inv_model) if capacities is None else pipe_diameter_mm
```

（实现时理清 inv_model 在 capacities 注入分支不存在的事实——op_diams 直接用注入的 pipe_diameter_mm（可为 None → 场景管径回退）。）

- [ ] **Step 4: 跑测试验证通过**

Run: `uv run pytest orchestration/tests/test_planning_capacities.py -v`
Expected: PASS（2 passed）

- [ ] **Step 5: 回归 API operation 路由测试**

Run: `uv run pytest orchestration/tests/test_api_operation.py orchestration/tests/test_api_optimize.py -x -q`
Expected: PASS（默认 None 行为不变）

- [ ] **Step 6: Commit**

```bash
git add orchestration/core/planning.py orchestration/tests/test_planning_capacities.py
git commit -m "feat(profiling): run_operation_pipeline 加可选 capacities 参数（注入时跳过内部投资 LP）+ 提取逻辑提为辅助函数"
```

---

## Task 8: orchestration/core/profiling 包 + runner

**Files:**
- Create: `orchestration/core/profiling/__init__.py`
- Create: `orchestration/core/profiling/runner.py`
- Test: `orchestration/tests/test_profiling_runner.py`

- [ ] **Step 1: 写失败测试**

```python
# orchestration/tests/test_profiling_runner.py
"""profiling runner 测试——monkeypatch 不跑真 LP。"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from orchestration.core.profiling.runner import run_profile


class FakeSolveResult:
    status = "optimal"
    objective = 1.0
    solver_time_s = 0.5


def test_run_profile_writes_json(tmp_path: Path) -> None:
    out = tmp_path / "profile.json"
    with patch("orchestration.core.profiling.runner.run_scenario_pipeline") as mock_pipeline, \
         patch("orchestration.core.profiling.runner.build_investment_model") as mock_build, \
         patch("orchestration.core.profiling.runner.solve") as mock_solve:
        mock_solve.return_value = FakeSolveResult()
        run_profile("virtual-small-001", threads=1, timeout=60, out=out)
    assert out.exists()
    data = json.loads(out.read_text())
    assert data["scenario"] == "virtual-small-001"
    assert data["threads"] == 1
    assert isinstance(data["tree"], dict)
    assert data["status"] == "ok"


def test_run_profile_records_stage_timing(tmp_path: Path) -> None:
    out = tmp_path / "profile.json"
    with patch("orchestration.core.profiling.runner.run_scenario_pipeline") as mock_pipeline, \
         patch("orchestration.core.profiling.runner.build_investment_model") as mock_build, \
         patch("orchestration.core.profiling.runner.solve") as mock_solve:
        mock_solve.return_value = FakeSolveResult()
        # runner 自身分段的计时（pipeline/build/solve 由 mock 代替，但
        # registry 记录 runner 内部包裹的 stage 节点）
        run_profile("virtual-small-001", threads=1, timeout=60, out=out)
    data = json.loads(out.read_text())
    assert "pipeline" in data["tree"] or "solve.total" in data["tree"] or "stage" in data["tree"]
```

（runner 的埋点设计：不依赖被 mock 函数的真实计时——runner 内用 profiling.timed 包三个调用段 `stage.pipeline`/`stage.build`/`stage.solve`，测试断言这些节点存在。）

- [ ] **Step 2: 跑测试验证失败**

Run: `uv run pytest orchestration/tests/test_profiling_runner.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'orchestration.core.profiling'`

- [ ] **Step 3: 实现 runner.py**

```python
"""run 子命令——跑场景全链路采集 registry 快照。

用法::

    uv run python -m orchestration.core.profiling run --scenario xian-54-001 \
        --threads 8 [--with-operation] [--with-mpc] [--repeat N] [--timeout 900] \
        [--out data/derived/profiling/xian-54-001.json]
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))


def _extract_investment_outputs(inv_model: Any):
    """从投资 LP 模型提取 capacities / storage / initial_soc（与 planning 同逻辑）。"""
    import pyomo.environ as pyo

    capacities: dict[str, dict[str, float]] = {}
    for i in inv_model.I:
        zone_vals: dict[str, float] = {}
        for z in inv_model.Z:
            val = pyo.value(inv_model.x_new[i, z])
            if val is not None and val > 1e-3:
                zone_vals[str(z)] = float(val)
        if zone_vals:
            capacities[str(i)] = zone_vals

    storage_capacities: dict[str, dict[str, float]] = {}
    initial_soc: dict[str, dict[str, float]] = {}
    for s in inv_model.S:
        sc_zone: dict[str, float] = {}
        soc_zone: dict[str, float] = {}
        for z in inv_model.Z:
            val = pyo.value(inv_model.x_new_storage[s, z], exception=False)
            if val is not None and val > 1e-3:
                sc_zone[str(z)] = float(val)
            soc_val = pyo.value(
                inv_model.x_soc[inv_model.T.first(), s, z], exception=False
            )
            if soc_val is not None:
                soc_zone[str(z)] = float(soc_val)
        if sc_zone:
            storage_capacities[str(s)] = sc_zone
        if soc_zone:
            initial_soc[str(s)] = soc_zone
    return capacities, storage_capacities, initial_soc


def run_profile(
    scenario: str,
    threads: int = 8,
    with_operation: bool = False,
    with_mpc: bool = False,
    repeat: int = 10,
    timeout: int = 900,
    out: Path | None = None,
) -> dict:
    """执行 profiling 运行并落盘 JSON。"""
    from thermanexus.data.pipeline import run_scenario_pipeline
    from thermanexus.optimization import solver as solver_mod
    from thermanexus.optimization.investment import build_investment_model
    from thermanexus.profiling import profiling

    scenario_path = f"data/derived/{scenario}/scenario.json"
    profiling.reset()
    profiling.enable()
    status = "ok"
    try:
        with profiling.timed("stage.pipeline"):
            pipeline = run_scenario_pipeline(
                scenario_id=scenario, scenario_path=scenario_path
            )
        with profiling.timed("stage.build"):
            model = build_investment_model(pipeline.config, pipeline.model_input)
        with profiling.timed("stage.solve"):
            result = solver_mod.solve(
                model, solver_timeout_s=timeout, threads=threads
            )
        if result.status not in ("ok", "optimal"):
            status = result.status

        if with_operation:
            from orchestration.core.planning import run_operation_pipeline

            with profiling.timed("stage.operation"):
                capacities, storage_capacities, initial_soc = _extract_investment_outputs(model)
                op_diams = solver_mod.invested_pipe_diameters_mm(model)
                run_operation_pipeline(
                    scenario,
                    capacities=capacities,
                    storage_capacities=storage_capacities,
                    initial_soc=initial_soc,
                    pipe_diameter_mm=op_diams or None,
                )

        mpc_entries: dict[str, list[float]] = {}
        if with_mpc:
            from orchestration.core.planning import run_mpc_closed_loop_pipeline

            for _ in range(repeat):
                profiling.reset()
                profiling.enable()
                with profiling.timed("stage.mpc"):
                    asyncio.run(
                        run_mpc_closed_loop_pipeline(
                            scenario, n_steps=1, mode="lp"
                        )
                    )
                snap = profiling.snapshot()
                for key in ("mpc.total", "mpc.step_lp", "mpc.step_nn", "mpc.fallback"):
                    node = snap.get(key)
                    if node:
                        mpc_entries.setdefault(key, []).append(node["elapsed_s"])
            # 恢复主 snapshot 语义：重置后仅保留 mpc 聚合
            profiling.reset()
            profiling.enable()

        tree = profiling.snapshot()
        if mpc_entries:
            tree["mpc.p50"] = {
                k: sorted(v)[len(v) // 2] for k, v in mpc_entries.items()
            }
            tree["mpc.p95"] = {
                k: sorted(v)[int(len(v) * 0.95)] for k, v in mpc_entries.items()
            }
    finally:
        profiling.disable()

    payload = {
        "scenario": scenario,
        "scenario_caliber": _zone_count(scenario),
        "threads": threads,
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "status": status,
        "tree": tree,
        "meta": {
            "with_operation": with_operation,
            "with_mpc": with_mpc,
            "repeat": repeat if with_mpc else 1,
            "timeout_s": timeout,
        },
    }
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def _zone_count(scenario: str) -> int:
    import json as _json

    p = Path(f"data/derived/{scenario}/scenario.json")
    if not p.exists():
        return 0
    data = _json.loads(p.read_text(encoding="utf-8"))
    return len(data.get("spatial", {}).get("zones", []))
```

`__init__.py`：

```python
"""orchestration profiling 消费方——run/sweep/report CLI 子命令。

依赖方向合法：orchestration → thermanexus（thermanexus 不反向感知）。
"""

from orchestration.core.profiling.runner import run_profile

__all__ = ["run_profile"]
```

- [ ] **Step 4: 跑测试验证通过**

Run: `uv run pytest orchestration/tests/test_profiling_runner.py -v`
Expected: PASS（2 passed）

- [ ] **Step 5: 真实小场景冒烟（virtual-small-001 秒级）**

Run: `uv run python -m orchestration.core.profiling.runner --help`
Expected: help 输出无异常

Run: `uv run python -c "from orchestration.core.profiling.runner import run_profile; print('import ok')"`
Expected: `import ok`

- [ ] **Step 6: Commit**

```bash
git add orchestration/core/profiling/ orchestration/tests/test_profiling_runner.py
git commit -m "feat(profiling): orchestration/core/profiling 包 + run 子命令（场景全链路采集 JSON 落盘）"
```

---

## Task 9: sweep 子命令

**Files:**
- Create: `orchestration/core/profiling/sweep.py`
- Test: `orchestration/tests/test_profiling_runner.py`（追加）

- [ ] **Step 1: 写失败测试（追加）**

```python
def test_sweep_runs_combo_grid(tmp_path: Path) -> None:
    from orchestration.core.profiling.sweep import run_sweep

    lp_file = tmp_path / "tiny.lp"
    lp_file.write_text(
        "Minimize\n obj: x\nSubject To\n c: x >= 1\nEnd\n",
        encoding="utf-8",
    )
    out = tmp_path / "sweep.json"
    run_sweep(
        lp_file=str(lp_file),
        presolve="on,off",
        threads="1,8",
        timeout=30,
        out=out,
    )
    data = json.loads(out.read_text())
    assert len(data["runs"]) == 4  # 2 presolve × 2 threads
    for run in data["runs"]:
        assert "params" in run and "elapsed_s" in run and "status" in run
```

- [ ] **Step 2: 跑测试验证失败**

Run: `uv run pytest orchestration/tests/test_profiling_runner.py::test_sweep_runs_combo_grid -v`
Expected: FAIL — ModuleNotFoundError

- [ ] **Step 3: 实现 sweep.py**

```python
"""sweep 子命令——HiGHS 参数扫掠（highspy 直连）。

用法::

    uv run python -m orchestration.core.profiling sweep --lp xian_inv.lp \
        --presolve on,off --threads 1,8 --simplex-strategy 0,4 \
        --solver simplex,ipm [--out sweep.json]
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))


def _build_and_dump(scenario: str, out: str) -> None:
    """构建投资 LP（iter0 松弛形态）并写盘 .lp（复用 profile_highs_direct 逻辑）。"""
    import pyomo.environ as pyo  # noqa: F401

    from thermanexus.data.pipeline import run_scenario_pipeline
    from thermanexus.optimization import solver as solver_mod
    from thermanexus.optimization.investment import build_investment_model
    from thermanexus.optimization.objectives import build_cost_objective

    scenario_path = f"data/derived/{scenario}/scenario.json"
    pipeline = run_scenario_pipeline(
        scenario_id=scenario, scenario_path=scenario_path
    )
    model = build_investment_model(pipeline.config, pipeline.model_input)
    build_cost_objective(model, getattr(model, "_config", None))
    seg_vars = {
        p: zv
        for p in model.P
        if (zv := getattr(model, f"_pipe_sos2_segment_{p}", None)) is not None
    }
    solver_mod._apply_pipe_segments(seg_vars, None)
    model.write(out, io_options={"symbolic_solver_labels": False})


def _combo_grid(**params: str) -> list[dict]:
    """把 "a,b" 风格参数展开为组合网格。"""
    keys = [k for k, v in params.items() if v]
    values = [v.split(",") for v in params.values() if v]
    combos: list[dict] = [{}]
    for key, choices in zip(keys, values):
        combos = [dict(c, **{key: choice}) for c in combos for choice in choices]
    return combos


def run_sweep(
    lp_file: str,
    presolve: str | None = None,
    threads: str | None = None,
    simplex_strategy: str | None = None,
    solver: str | None = None,
    timeout: int = 600,
    out: Path | None = None,
) -> dict:
    """对 .lp 文件跑参数组合扫掠并落盘 JSON。"""
    import highspy

    combos = _combo_grid(
        presolve=presolve, threads=threads,
        simplex_strategy=simplex_strategy, solver=solver,
    )
    runs: list[dict] = []
    for combo in combos:
        h = highspy.Highs()
        h.setOptionValue("log_to_console", False)
        h.setOptionValue("time_limit", timeout)
        for key, val in combo.items():
            if key == "simplex_strategy":
                h.setOptionValue(key, int(val))
            elif key == "threads":
                h.setOptionValue(key, int(val))
            else:
                h.setOptionValue(key, val)
        t0 = time.perf_counter()
        h.readModel(lp_file)
        h.run()
        dt = time.perf_counter() - t0
        status = str(h.getModelStatus())
        obj = None
        if status == "kOptimal":
            obj = float(h.getObjectiveValue())
        info = h.getInfo()
        runs.append({
            "params": combo,
            "elapsed_s": float(dt),
            "status": status,
            "obj": obj,
            "iterations": int(info.simplex_iteration_count),
        })

    payload = {"lp": str(lp_file), "timeout_s": timeout, "runs": runs}
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lp", default=None, help=".lp 文件路径（无则用 --scenario 构建）")
    parser.add_argument("--scenario", default="virtual-small-001")
    parser.add_argument("--presolve", default=None, help="on,off")
    parser.add_argument("--threads", default=None, help="1,8")
    parser.add_argument("--simplex-strategy", default=None, help="0,4")
    parser.add_argument("--solver", default=None, help="simplex,ipm")
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)

    lp_file = args.lp
    if lp_file is None or not Path(lp_file).exists():
        lp_file = f"data/derived/profiling/{args.scenario}_inv.lp"
        _build_and_dump(args.scenario, lp_file)
    payload = run_sweep(
        lp_file, args.presolve, args.threads, args.simplex_strategy,
        args.solver, args.timeout,
        Path(args.out) if args.out else None,
    )
    print(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: 跑测试验证通过**

Run: `uv run pytest orchestration/tests/test_profiling_runner.py::test_sweep_runs_combo_grid -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add orchestration/core/profiling/sweep.py orchestration/tests/test_profiling_runner.py
git commit -m "feat(profiling): sweep 子命令——HiGHS 参数组合扫掠（highspy 直连，JSON 落盘）"
```

---

## Task 10: report 子命令 + CLI 入口

**Files:**
- Create: `orchestration/core/profiling/report.py`
- Create: `orchestration/core/profiling/__main__.py`
- Test: `orchestration/tests/test_profiling_runner.py`（追加）

- [ ] **Step 1: 写失败测试（追加）**

```python
def test_report_generates_markdown(tmp_path: Path) -> None:
    from orchestration.core.profiling.report import render_report

    payload = {
        "scenario": "virtual-small-001",
        "threads": 8,
        "status": "ok",
        "tree": {
            "pipeline.total": {"count": 1, "elapsed_s": 2.5, "children": {
                "pipeline.weather": {"count": 1, "elapsed_s": 1.0, "children": {}},
            }},
            "solve.total": {"count": 1, "elapsed_s": 30.0, "children": {
                "solve.lp.0": {"count": 1, "elapsed_s": 20.0, "children": {}},
                "solve.lp.1": {"count": 1, "elapsed_s": 10.0, "children": {}},
            }},
        },
    }
    md = render_report(payload)
    assert "# Profiling" in md
    assert "virtual-small-001" in md
    assert "pipeline.total" in md
    assert "solve.lp.0" in md
    assert "最慢" in md
```

- [ ] **Step 2: 跑测试验证失败**

Run: `uv run pytest orchestration/tests/test_profiling_runner.py::test_report_generates_markdown -v`
Expected: FAIL — ModuleNotFoundError

- [ ] **Step 3: 实现 report.py**

```python
"""report 子命令——profiling JSON → Markdown 分层报告。"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))


def _tree_rows(
    node: dict[str, Any], prefix: str = "", depth: int = 0,
) -> list[tuple[str, int, float]]:
    rows: list[tuple[str, int, float]] = []
    for name, data in sorted(
        node.items(), key=lambda kv: -kv[1].get("elapsed_s", 0.0)
    ):
        full = f"{prefix}{name}" if prefix else name
        rows.append((full, data.get("count", 0), data.get("elapsed_s", 0.0)))
        children = data.get("children", {})
        if children:
            rows.extend(_tree_rows(children, prefix=f"{full}.", depth=depth + 1))
    return rows


def render_report(payload: dict[str, Any]) -> str:
    tree = payload.get("tree", {})
    total = sum(v.get("elapsed_s", 0.0) for v in tree.values())
    rows = _tree_rows(tree)

    lines: list[str] = []
    lines.append(f"# Profiling 报告——{payload.get('scenario', 'unknown')}")
    lines.append("")
    lines.append(f"- **status**: {payload.get('status')}")
    lines.append(f"- **threads**: {payload.get('threads')}")
    lines.append(f"- **总耗时**: {total:.1f}s")
    lines.append(f"- **meta**: {json.dumps(payload.get('meta', {}), ensure_ascii=False)}")
    lines.append("")

    lines.append("## 分层耗时")
    lines.append("")
    lines.append("| 节点 | count | elapsed_s | 占比 |")
    lines.append("|---|---|---|---|")
    for name, count, elapsed in rows:
        pct = f"{elapsed / total * 100:.1f}%" if total > 0 else "-"
        lines.append(f"| `{name}` | {count} | {elapsed:.2f} | {pct} |")
    lines.append("")

    if rows:
        top5 = sorted(rows, key=lambda r: -r[2])[:5]
        lines.append("## 最慢节点 TOP5")
        lines.append("")
        for i, (name, count, elapsed) in enumerate(top5, 1):
            lines.append(f"{i}. `{name}` — {elapsed:.2f}s（count={count}）")
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", required=True, help="profiling JSON 文件")
    parser.add_argument("--out", default=None, help="Markdown 输出路径")
    args = parser.parse_args(argv)

    payload = json.loads(Path(args.json).read_text(encoding="utf-8"))
    md = render_report(payload)
    if args.out:
        Path(args.out).write_text(md, encoding="utf-8")
        print(f"written: {args.out}")
    else:
        print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

`__main__.py`：

```python
"""orchestration.core.profiling CLI 入口。

用法::

    uv run python -m orchestration.core.profiling run --scenario xian-54-001 --threads 8
    uv run python -m orchestration.core.profiling sweep --lp xian_inv.lp --presolve on,off
    uv run python -m orchestration.core.profiling report --json profile.json
"""

from __future__ import annotations

import argparse
import sys


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="场景全链路采集")
    p_run.add_argument("--scenario", required=True)
    p_run.add_argument("--threads", type=int, default=8)
    p_run.add_argument("--with-operation", action="store_true")
    p_run.add_argument("--with-mpc", action="store_true")
    p_run.add_argument("--repeat", type=int, default=10)
    p_run.add_argument("--timeout", type=int, default=900)
    p_run.add_argument("--out", default=None)
    p_run.set_defaults(func=_cmd_run)

    p_sweep = sub.add_parser("sweep", help="HiGHS 参数扫掠")
    p_sweep.add_argument("--lp", default=None)
    p_sweep.add_argument("--scenario", default="virtual-small-001")
    p_sweep.add_argument("--presolve", default=None)
    p_sweep.add_argument("--threads", default=None)
    p_sweep.add_argument("--simplex-strategy", default=None)
    p_sweep.add_argument("--solver", default=None)
    p_sweep.add_argument("--timeout", type=int, default=600)
    p_sweep.add_argument("--out", default=None)
    p_sweep.set_defaults(func=_cmd_sweep)

    p_report = sub.add_parser("report", help="JSON → Markdown")
    p_report.add_argument("--json", required=True)
    p_report.add_argument("--out", default=None)
    p_report.set_defaults(func=_cmd_report)

    args = parser.parse_args()
    return args.func(args)


def _cmd_run(args: argparse.Namespace) -> int:
    from orchestration.core.profiling.runner import run_profile
    from pathlib import Path

    payload = run_profile(
        args.scenario,
        threads=args.threads,
        with_operation=args.with_operation,
        with_mpc=args.with_mpc,
        repeat=args.repeat,
        timeout=args.timeout,
        out=Path(args.out) if args.out else None,
    )
    import json

    print(json.dumps(payload, indent=2))
    return 0


def _cmd_sweep(args: argparse.Namespace) -> int:
    from orchestration.core.profiling.sweep import main as sweep_main

    return sweep_main([
        *(("--lp", args.lp) if args.lp else ()),
        "--scenario", args.scenario,
        *(("--presolve", args.presolve) if args.presolve else ()),
        *(("--threads", args.threads) if args.threads else ()),
        *(("--simplex-strategy", args.simplex_strategy) if args.simplex_strategy else ()),
        *(("--solver", args.solver) if args.solver else ()),
        "--timeout", str(args.timeout),
        *(("--out", args.out) if args.out else ()),
    ])


def _cmd_report(args: argparse.Namespace) -> int:
    from orchestration.core.profiling.report import main as report_main

    return report_main(
        [f"--json={args.json}", *(("--out", args.out) if args.out else ())]
    )


if __name__ == "__main__":
    raise SystemExit(main())
```

`__init__.py` 更新：

```python
"""orchestration profiling 消费方——run/sweep/report CLI 子命令。"""

from orchestration.core.profiling.runner import run_profile

__all__ = ["run_profile"]
```

（保持简单——CLI 入口经 `__main__.py`，无需在 `__init__.py` 导出 sweep/report。）

- [ ] **Step 4: 跑测试验证通过**

Run: `uv run pytest orchestration/tests/test_profiling_runner.py -v`
Expected: PASS（4 passed）

- [ ] **Step 5: CLI 冒烟**

Run: `uv run python -m orchestration.core.profiling --help`
Expected: 三个子命令帮助正常输出

- [ ] **Step 6: Commit**

```bash
git add orchestration/core/profiling/report.py orchestration/core/profiling/__main__.py orchestration/tests/test_profiling_runner.py
git commit -m "feat(profiling): report 子命令（JSON→Markdown）+ __main__ CLI 入口"
```

---

## Task 11: 临时脚本处置 + sbatch 模板 + 版本 + 文档

**Files:**
- Delete: `scripts/profile_s2_investment_lp.py`
- Delete: `scripts/profile_highs_direct.py`
- Create: `scripts/sbatch_profile.sbatch`
- Modify: `pyproject.toml`、`uv.lock`、`frontend/package.json`、`frontend/package-lock.json`（版本 0.1.36）
- Modify: `orchestration/CLAUDE.md`

- [ ] **Step 1: 删除临时脚本**

```bash
git rm scripts/profile_s2_investment_lp.py scripts/profile_highs_direct.py
```

验证：`git status --short | grep profile` 应只剩 `scripts/sbatch_profile.sbatch`（未跟踪前）。

- [ ] **Step 2: 创建 sbatch 模板**

```bash
#!/bin/bash
#SBATCH --job-name=profile
#SBATCH --output=logs/profile_%A_%a.log
#SBATCH --error=logs/profile_%A_%a.log
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --time=02:00:00
#SBATCH --array=0-5

# 批量并行 profiling（吞吐预算场景）——sweep 参数对照请串行跑（测量精度口径）。
# 用法: SCENARIOS="xian-54-001 xian-100-001" sbatch scripts/sbatch_profile.sbatch
set -euo pipefail
cd /home/ZWZ/ZWZ/CP-202611

IFS=' ' read -r -a SCENARIO_ARR <<< "${SCENARIOS:-virtual-small-001}"
SCENARIO="${SCENARIO_ARR[$SLURM_ARRAY_TASK_ID]}"

# worktree 裸 venv 无本地包——必须 PYTHONPATH=.（3549/3550 教训）
export PYTHONPATH=.
mkdir -p data/derived/profiling
uv run python -m orchestration.core.profiling run \
    --scenario "$SCENARIO" \
    --threads 8 \
    --timeout 900 \
    --out "data/derived/profiling/${SCENARIO}.json"
```

- [ ] **Step 3: 版本 bump 0.1.35 → 0.1.36**

`pyproject.toml`：`version = "0.1.36"`；`uv.lock`：`uv lock` 重新生成（或手动改 `version = "0.1.36"` 两处后 `uv lock` 校验）；`frontend/package.json`：`"version": "0.1.36"`；`frontend/package-lock.json`：顶部 `"version": "0.1.36"` + packages[""].version。

- [ ] **Step 4: orchestration/CLAUDE.md 增补用法一节**

在 `## 端点表` 之前（或 `## 关键约定` 之后）插入：

```markdown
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
```

- [ ] **Step 5: 全量回归**

Run: `uv run pytest tests/test_profiling.py orchestration/tests/test_profiling_runner.py orchestration/tests/test_planning_capacities.py -v`
Expected: PASS

Run: `uv run ruff check thermanexus/ orchestration/ scripts/`
Expected: 无新错误

Run: `uv run mypy --strict thermanexus/ orchestration/`
Expected: 无新错误（新文件需满足 strict——`_Node`、`Any` 使用处按需显式标注）

- [ ] **Step 6: Commit**

```bash
git add -A pyproject.toml uv.lock frontend/package.json frontend/package-lock.json orchestration/CLAUDE.md scripts/sbatch_profile.sbatch
git commit -m "chore(profiling): 临时脚本并入模块删除 + sbatch 模板 + 版本 0.1.36 + 文档"
```

---

## Task 12: 全量回归 + 验收

- [ ] **Step 1: 全量测试**

Run: `uv run pytest -v --cov=thermanexus --cov=orchestration --cov-report=term-missing 2>&1 | tail -30`
Expected: 全绿或仅 flake 类失败（fluent/lammps 常驻负载下 LP 超时 flake 属已知；隔离复跑确认）

- [ ] **Step 2: 验收 2——真实小场景端到端**

Run: `uv run python -m orchestration.core.profiling run --scenario virtual-small-001 --threads 8 --out data/derived/profiling/virtual-small-001.json`
Expected: JSON 落盘，tree 含 pipeline.*/build.*/solve.* 节点

Run: `uv run python -m orchestration.core.profiling report --json data/derived/profiling/virtual-small-001.json --out data/derived/profiling/virtual-small-001.md`
Expected: Markdown 含分层表 + 最慢 TOP5

- [ ] **Step 3: 验收 3——sweep 参数对照**

Run: `uv run python -m orchestration.core.profiling sweep --lp data/derived/profiling/virtual-small-001_inv.lp --presolve on,off --threads 1,8 --out data/derived/profiling/sweep-virtual-small.json`
Expected: 4 组合对照表落盘

- [ ] **Step 4: 验收 5——run_operation_pipeline 兼容**

Run: `uv run pytest orchestration/tests/test_api_operation.py -x -q`
Expected: PASS（默认 None 行为不变）

- [ ] **Step 5: git 状态核对**

Run: `git status --short`
Expected: 无未提交残留（临时脚本已删、新文件已提交）

---

## Self-Review 记录

**Spec 覆盖**：
- §2 hook 原语 → Task 1；§2.2 埋点清单 → Task 3/4/5/6（build.objective 在 solve 内——Task 5；register 包装——Task 2）
- §3 runner → Task 8；sweep → Task 9；report → Task 10；F1 capacities → Task 7；F5 MPC async/backend → Task 8（mode="lp" 默认，backend 默认构造）
- §4 并行 → Task 11 sbatch 模板；§5 错误处理 → Task 8 status 记录 + Task 9 单组合继续
- §6 测试 → Task 1/2/7/8/9/10 + Task 12 回归；F7 错误分支覆盖 → Task 8 status 测试
- §7 脚本处置/版本 → Task 11；§8 验收 → Task 12

**占位符检查**：Task 7 的 patch 目标以实际 import 形态为准（已注记）；Task 3 assemble 参数"照抄原文"（已注记——不改变参数列表）。其余步骤均为完整代码。

**类型一致性**：`run_profile(scenario, threads, with_operation, with_mpc, repeat, timeout, out)` 在 runner/__main__ 中一致；`run_sweep(lp_file, presolve, threads, simplex_strategy, solver, timeout, out)` 一致；`render_report(payload)` 一致。`_extract_investment_outputs` 返回三元组在 planning 与 runner 中签名一致。
