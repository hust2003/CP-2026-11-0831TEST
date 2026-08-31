# Orchestration 顶级编排层重构 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** orchestration 提升为顶级包 + 唯一后端服务（:8002），thermanexus/thermasim 纯库化（删除各自 `api/`），frontend 单接入 orchestration，并新增 `/pipeline/run` 一键决策流程 + 无解诊断。

**Architecture:** 依赖方向反转（orchestration → thermanexus/thermasim，进程内组合，零 HTTP 跨服务）；`core/` 零 HTTP 编排核心（协议注入）+ `api/` 薄壳；in-process SimulatorBackend（单槽全局引擎）；Pipeline 阶段函数从路由下沉 core，分步端点与一键端点复用同实现。

**Tech Stack:** FastAPI + uvicorn（:8002，唯一后端），Pyomo/HiGHS（LP），thermasim SimulationEngine（in-process），Next.js 16（:3000），ruff/mypy --strict/pytest --cov-fail-under=80/tsc。

**Spec:** `docs/superpowers/specs/2026-08-06-orchestration-top-level-design.md`

**基线:** 基于当前 main（`854d1a3`）开 worktree `feat/orchestration-top-level`（spec 决策：与 S1 并行；S1 已合并，无冲突风险）。

**实施注意（与 spec 的执行层偏离，实施者知悉）：**
- **pyproject web 依赖**：spec 写「fastapi/uvicorn/httpx 移入 `[project.optional-dependencies]` web 组」。单 pyproject monorepo 下，移入 optional 组会导致 `uv sync`（默认不含 extras）后 uvicorn/fastapi 消失、所有启动脚本与 Dev Commands 需加 `--extra web`，遗漏即坏。实施采用**保留在根 `[project].dependencies`**（orchestration 消费同一依赖集）——依赖瘦身的实质（thermanexus/thermasim 核心代码零 web import）已由搬迁达成，pyproject 无需动 web 依赖（T18 只动 pytest 配置与版本号）。
- **`routes/sensitivity.py` 的流程函数**：M3 T13 提取到 `core/planning.py` 时，以「保持行为、仅改 import」为唯一目标，不重构内部逻辑。

---

## M1 骨架 + core 迁移

### Task 1: orchestration 包骨架 + core 迁移

**Files:**
- Create: `orchestration/__init__.py`（重写）、`orchestration/core/__init__.py`、`orchestration/backends/__init__.py`、`orchestration/api/__init__.py`、`orchestration/tests/__init__.py`
- Move: `thermanexus/orchestration/assemble.py` → `orchestration/core/assemble.py`
- Move: `thermanexus/orchestration/mpc_closed_loop.py` → `orchestration/core/closed_loop.py`
- Modify: `orchestration/core/closed_loop.py`（同包 import 修正）

- [ ] **Step 1: 创建目录结构**

```bash
cd /home/ZWZ/ZWZ/CP-202611
mkdir -p orchestration/core orchestration/backends orchestration/api orchestration/tests
touch orchestration/core/__init__.py orchestration/backends/__init__.py orchestration/api/__init__.py orchestration/tests/__init__.py
git mv thermanexus/orchestration/assemble.py orchestration/core/assemble.py
git mv thermanexus/orchestration/mpc_closed_loop.py orchestration/core/closed_loop.py
```

- [ ] **Step 2: 修正 closed_loop.py 同包 import**

[orchestration/core/closed_loop.py](orchestration/core/closed_loop.py) 第 23 行改为：

```python
from orchestration.core.assemble import ClosedLoopInputs
```

（文件内其余 `thermanexus.control.mpc`、`contracts` import 不变。）

- [ ] **Step 3: 重写 orchestration/__init__.py（从 core 导出，保持 9 符号不变）**

```python
"""orchestration — 顶级编排层：决策流程编排 + 唯一后端服务。

core/ 零 HTTP（装配、闭环、pipeline、诊断）；api/ 薄 HTTP 壳。
依赖 thermanexus + thermasim + contracts（进程内组合）。
spec：docs/superpowers/specs/2026-08-06-orchestration-top-level-design.md
"""

from orchestration.core.assemble import (
    ClosedLoopInputs,
    assemble_closed_loop_inputs,
    ensure_derived,
    load_techno_economic,
    materialize_derived,
    shifted_weather_profile,
)
from orchestration.core.closed_loop import (
    ClosedLoopResult,
    SimulatorBackend,
    run_mpc_closed_loop,
)

__all__ = [
    "ClosedLoopInputs",
    "ClosedLoopResult",
    "SimulatorBackend",
    "assemble_closed_loop_inputs",
    "ensure_derived",
    "load_techno_economic",
    "materialize_derived",
    "run_mpc_closed_loop",
    "shifted_weather_profile",
]
```

- [ ] **Step 4: 删除旧包残留**

```bash
rm -rf thermanexus/orchestration
```

- [ ] **Step 5: 验证 core 可导入**

```bash
uv run python -c "
from orchestration import ensure_derived, run_mpc_closed_loop, SimulatorBackend
from orchestration.core import assemble, closed_loop
print('core OK')
"
```

Expected: `core OK`

- [ ] **Step 6: 修复任何其他文件对 `thermanexus.orchestration` 的 import**

```bash
grep -rn "thermanexus\.orchestration" --include="*.py" . | grep -v __pycache__ | grep -v ".venv"
```

逐个改（当前已知：无 M1 阶段除 core 外的引用——`orchestration/core/closed_loop.py` 已修；`thermanexus/api/` 下引用留到 M2 T7 一起改）。

- [ ] **Step 7: 提交**

```bash
git add -A
git commit -m "refactor(orchestration): 顶级包骨架 + core 迁移（assemble/closed_loop，公开导出不变）"
```

---

### Task 2: backends/thermasim_paths.py 迁入

**Files:**
- Move: `thermasim/api/scenario_paths.py` → `orchestration/backends/thermasim_paths.py`

- [ ] **Step 1: git mv**

```bash
git mv thermasim/api/scenario_paths.py orchestration/backends/thermasim_paths.py
```

- [ ] **Step 2: 验证模块可导入（行为不变）**

```bash
uv run python -c "
from orchestration.backends.thermasim_paths import scenario_path
print(scenario_path('xian-001'))
"
```

Expected: `data/derived/xian-001/scenario.json`（`THERMANEXUS_CONFIG_DIR` 覆盖仍生效）

- [ ] **Step 3: 提交**

```bash
git add -A
git commit -m "refactor(thermasim): scenario_paths 路径助手迁入 orchestration/backends（api/ 即将删除）"
```

---

### Task 3: backends/thermasim.py — in-process SimulatorBackend（TDD）

**Files:**
- Create: `orchestration/backends/thermasim.py`
- Test: `orchestration/tests/test_backends_thermasim.py`

- [ ] **Step 1: 写失败测试**

```python
"""orchestration.backends.thermasim — in-process backend 测试（零 HTTP）。"""

from __future__ import annotations

import asyncio

import pytest

from contracts import ControlCommand, Observation, WeatherProfile
from orchestration.backends.thermasim import (
    EngineNotInitializedError,
    SimulateEngineState,
    ThermasimBackend,
    build_engine,
    reset_engine,
)

OBS = Observation(
    zone_indoor_temps={"zone_a": 20.0},
    storage_soc={},
    t_outdoor=[0.0],
)


def _weather(window: int = 80) -> WeatherProfile:
    return WeatherProfile(
        timesteps=list(range(window)),
        TAmbient=[0.0] * window,
        GHI=[0.0] * window,
        wind_speed=[1.0] * window,
    )


class FakeEngine:
    """最小引擎替身：warm_up 返回给定观测，step 返回推进后的观测。"""

    steps = 0

    def __init__(self, weather_profile: WeatherProfile) -> None:
        self.weather_profile = weather_profile

    def warm_up(self, hours: float) -> Observation:
        return OBS

    def step(self, command: ControlCommand) -> Observation:
        FakeEngine.steps += 1
        return OBS


def test_build_engine_fallback_path() -> None:
    """兜底路径（无 city/scenario_id）→ generation pipeline 默认引擎可构建。"""
    engine = build_engine(
        city=None,
        scenario_id=None,
        weather_profile=_weather(),
        dt_min=60,
    )
    obs = engine.warm_up(hours=72.0)
    assert obs.zone_indoor_temps != {}


@pytest.mark.parametrize("field", ["zone_indoor_temps", "storage_soc"])
def test_backend_init_stores_single_slot(monkeypatch, field: str) -> None:
    """init → 单槽引擎 + warm-up 观测回传（last-init-wins）。"""
    monkeypatch.setattr(
        "orchestration.backends.thermasim.build_engine",
        lambda **kw: FakeEngine(kw["weather_profile"]),
    )
    reset_engine()
    backend = ThermasimBackend()
    obs = asyncio.run(
        backend.init(city="测试市", scenario_id="s1", weather_profile=_weather())
    )
    assert obs == OBS
    assert SimulateEngineState.engine is not None
    assert isinstance(SimulateEngineState.engine, FakeEngine)
    # last-init-wins：再次 init 覆盖
    asyncio.run(
        backend.init(city="测试市", scenario_id="s2", weather_profile=_weather())
    )
    assert isinstance(SimulateEngineState.engine, FakeEngine)


def test_backend_step_requires_init() -> None:
    """未 init 直接 step → EngineNotInitializedError。"""
    reset_engine()
    backend = ThermasimBackend()
    with pytest.raises(EngineNotInitializedError):
        asyncio.run(backend.step(ControlCommand(timestep=0, source_setpoints={})))


def test_backend_step_advances_engine(monkeypatch) -> None:
    """init 后 step → 引擎推进，返回观测。"""
    monkeypatch.setattr(
        "orchestration.backends.thermasim.build_engine",
        lambda **kw: FakeEngine(kw["weather_profile"]),
    )
    reset_engine()
    backend = ThermasimBackend()
    asyncio.run(
        backend.init(city="测试市", scenario_id="s1", weather_profile=_weather())
    )
    FakeEngine.steps = 0
    obs = asyncio.run(
        backend.step(ControlCommand(timestep=0, source_setpoints={}))
    )
    assert obs == OBS
    assert FakeEngine.steps == 1
    reset_engine()
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest orchestration/tests/test_backends_thermasim.py -v`
Expected: FAIL（ModuleNotFoundError: orchestration.backends.thermasim）

- [ ] **Step 3: 实现 backends/thermasim.py**

```python
"""orchestration.backends.thermasim — in-process SimulatorBackend 实现。

直接驱动 thermasim.simulation.engine（进程内，零 HTTP）。同步段
（warm_up / step / generation）由 FastAPI 线程池或 asyncio.to_thread 承载。

会话管理：进程内**单槽全局**引擎（对应旧 thermasim ``app.state.sim_engine``
语义，last-init-wins）——/simulate/step 请求体无 scenario_id、frontend
init 不传 city/scenario_id，故不做注册表（spec 审查 F1）。
"""

from __future__ import annotations

import json
from typing import Any

from contracts import ControlCommand, Observation, WeatherProfile
from contracts.scenario import ScenarioModel
from contracts.sim_spec import scenario_to_sim_spec
from thermasim.data.sim_spec_assembler import assemble_sim_spec
from thermasim.generation.pipeline import run_generation_pipeline
from thermasim.simulation.engine import SimulationEngine

from orchestration.backends.thermasim_paths import scenario_path


class EngineNotInitializedError(RuntimeError):
    """模拟引擎未初始化（对应旧 HTTP 400 "Not initialized"）。"""


class SimulateEngineState:
    """进程内单槽引擎状态（模块级，对应旧 app.state.sim_engine）。"""

    engine: SimulationEngine | None = None


def reset_engine() -> None:
    """测试辅助：清空单槽引擎。"""
    SimulateEngineState.engine = None


def get_engine() -> SimulationEngine:
    """取当前引擎，未初始化抛 EngineNotInitializedError。"""
    engine = SimulateEngineState.engine
    if engine is None:
        raise EngineNotInitializedError(
            "Not initialized. Call /simulate/init first."
        )
    return engine


def _default_pipeline_params() -> dict[str, Any]:
    """最小有效 2-zone 生成参数（旧 thermasim server._default_pipeline_params 原样）。"""
    from contracts import (
        NATIONAL_BIOMASS_PRICE_CNY,
        NATIONAL_COAL_PRICE_CNY,
        NATIONAL_ELECTRICITY_PRICE_CNY_PER_MWH,
        NATIONAL_GAS_PRICE_CNY,
    )

    return {
        "city": {"name": "Beijing", "lat": 39.9, "lng": 116.4},
        "zones": [
            {
                "id": "zone_a",
                "name": "Zone A",
                "building_mix": {"residential_heavy": 0.6, "commercial": 0.4},
            },
            {
                "id": "zone_b",
                "name": "Zone B",
                "building_mix": {"residential_light": 0.5, "commercial": 0.5},
            },
        ],
        "temporal": {
            "heating_season": {"start": "11-01", "end": "11-03"},
            "time_resolution_h": 1,
        },
        "economic": {
            "fuel_prices": {
                "natural_gas_CNY_per_MWh": NATIONAL_GAS_PRICE_CNY,
                "biomass_CNY_per_MWh": NATIONAL_BIOMASS_PRICE_CNY,
                "coal_CNY_per_MWh": NATIONAL_COAL_PRICE_CNY,
            },
            "electricity_price_CNY_per_MWh": NATIONAL_ELECTRICITY_PRICE_CNY_PER_MWH,
            "carbon_price_CNY_per_tCO2": 0.0,
        },
        "tech_mix": {
            "source_types": ["gas_boiler", "air_source_hp"],
            "storage_types": ["water_tank"],
        },
        "network_pipe_density": 1.0,
        "random_seed": 42,
    }


def build_engine(
    *,
    city: str | None,
    scenario_id: str | None,
    weather_profile: WeatherProfile,
    dt_min: int,
    random_seed: int | None = None,
) -> SimulationEngine:
    """构建仿真引擎（simulate/init 三路径，语义同旧 thermasim server）。

    - ``city`` 提供：新主路径——composer 产出 + derived 组装 SimSpec
    - 仅 ``scenario_id``：deprecated——``scenario_path`` 加载 ScenarioModel
    - 都无：generation pipeline 兜底 2-zone 默认场景
    """
    if city is not None:
        sim_spec = assemble_sim_spec(city=city, scenario_id=scenario_id)
        return SimulationEngine(
            sim_spec=sim_spec,
            weather=weather_profile,
            dt_min=dt_min,
            random_seed=random_seed,
        )
    if scenario_id is not None:
        scenario_file = scenario_path(scenario_id)
        if not scenario_file.is_file():
            raise FileNotFoundError(
                f"Scenario file not found: {scenario_file}"
            )
        scenario = ScenarioModel.model_validate(
            json.loads(scenario_file.read_text(encoding="utf-8"))
        )
        sim_spec = scenario_to_sim_spec(scenario)
        return SimulationEngine(
            sim_spec=sim_spec,
            weather=weather_profile,
            dt_min=dt_min,
            random_seed=random_seed,
        )
    params = _default_pipeline_params()
    result = run_generation_pipeline(params)
    scenario = result["scenario"]
    sim_weather = WeatherProfile(**result["weather"])
    sim_spec = scenario_to_sim_spec(scenario)
    return SimulationEngine(
        sim_spec=sim_spec,
        weather=sim_weather,
        dt_min=dt_min,
        random_seed=random_seed,
    )


class ThermasimBackend:
    """``SimulatorBackend`` 的 in-process 实现（spec §5）。

    行为语义与旧 HTTP 版一致（init 走主路径 / step 推进），只去掉网络往返。
    失败直接抛底层异常（FileNotFoundError → 404、EngineNotInitializedError →
    400），由路由层映射。
    """

    def __init__(self, dt_min: int = 60) -> None:
        self._dt_min = dt_min

    async def init(
        self,
        *,
        city: str,
        scenario_id: str,
        weather_profile: WeatherProfile,
    ) -> Observation:
        engine = build_engine(
            city=city,
            scenario_id=scenario_id,
            weather_profile=weather_profile,
            dt_min=self._dt_min,
        )
        SimulateEngineState.engine = engine
        return engine.warm_up(hours=72.0)

    async def step(self, command: ControlCommand) -> Observation:
        return get_engine().step(command)
```

注意：`ThermasimBackend.init`/`step` 内 `warm_up`/`step` 是同步 CPU 段——闭环驱动方
（`run_mpc_closed_loop` 调用侧在 api 路由）已用 `asyncio.to_thread` 承载 controller
同步段；本实现保持同步调用，由调用方上下文决定线程承载。

- [ ] **Step 4: 运行确认通过**

Run: `uv run pytest orchestration/tests/test_backends_thermasim.py -v`
Expected: 4 passed（`test_build_engine_fallback_path` 可能稍慢——generation pipeline 秒级）

- [ ] **Step 5: 提交**

```bash
git add orchestration/
git commit -m "feat(orchestration): backends/thermasim in-process 实现——单槽引擎 + 三路径构建（TDD）"
```

---

### Task 4: test_orchestration 测试迁移

**Files:**
- Move: `tests/test_orchestration/test_assemble.py` → `orchestration/tests/test_assemble.py`
- Move: `tests/test_orchestration/test_closed_loop.py` → `orchestration/tests/test_closed_loop.py`
- Modify: 两个文件的 import

- [ ] **Step 1: git mv + import 修正**

```bash
cd /home/ZWZ/ZWZ/CP-202611
git mv tests/test_orchestration/test_assemble.py orchestration/tests/test_assemble.py
git mv tests/test_orchestration/test_closed_loop.py orchestration/tests/test_closed_loop.py
rmdir tests/test_orchestration 2>/dev/null || true
sed -i 's/from thermanexus\.orchestration\.assemble/from orchestration.core.assemble/g' orchestration/tests/test_assemble.py
sed -i 's/from thermanexus\.orchestration\.mpc_closed_loop/from orchestration.core.closed_loop/g' orchestration/tests/test_closed_loop.py
grep -rn "thermanexus\.orchestration" orchestration/tests/ || echo "no stale imports"
```

Expected: `no stale imports`

- [ ] **Step 2: 运行确认通过**

Run: `uv run pytest orchestration/tests/test_assemble.py orchestration/tests/test_closed_loop.py -v`
Expected: PASS（原 test_orchestration 全绿，fake backend 闭环不受影响）

- [ ] **Step 3: 提交**

```bash
git add -A
git commit -m "test(orchestration): test_orchestration 迁移至顶级包 tests（import 改 orchestration.core.*）"
```

---

### Task 5: pytest 配置 + M1 验证

**Files:**
- Modify: `pyproject.toml`（[tool.pytest.ini_options] + [tool.coverage.run]）

- [ ] **Step 1: pyproject 三处配置更新**

[pyproject.toml](pyproject.toml)：

```toml
[tool.pytest.ini_options]
testpaths = ["tests", "orchestration/tests"]
addopts = [
    "-v",
    "--cov=thermanexus",
    "--cov=thermasim",
    "--cov=orchestration",
    "--cov-report=term-missing",
    "--cov-fail-under=80",
]
pythonpath = ["."]
```

```toml
[tool.coverage.run]
source = ["thermanexus", "thermasim", "orchestration"]
```

- [ ] **Step 2: M1 验证——orchestration 测试 + 库级回归**

```bash
uv run pytest orchestration/tests/ -v
uv run pytest tests/test_thermasim tests/test_mpc.py -q
```

Expected: orchestration 测试全绿；thermasim/MPC 库测试不回归（thermanexus/api 仍引用旧路径——其 import 断点属于 M2 范围，本步只跑不涉 api 的测试）

- [ ] **Step 3: 提交**

```bash
git add pyproject.toml
git commit -m "chore(pytest): testpaths/--cov/source 纳入 orchestration 顶级包（M1）"
```

**M1 完成** —— 里程碑验证：`orchestration/` 顶级包可导入、core 测试全绿、旧 thermanexus/orchestration 已删、pytest 收集 orchestration/tests。

---

## M2 端点全量搬迁

### Task 6: api 骨架 + schemas 合并

**Files:**
- Move: `thermanexus/api/schemas.py` → `orchestration/api/schemas.py`
- Move: `thermasim/api/schemas.py` → 内容并入 `orchestration/api/schemas.py`（删除原文件）
- Create: `orchestration/api/routes/__init__.py`（空）

- [ ] **Step 1: schemas 主文件迁移**

```bash
cd /home/ZWZ/ZWZ/CP-202611
git mv thermanexus/api/schemas.py orchestration/api/schemas.py
touch orchestration/api/routes/__init__.py
```

- [ ] **Step 2: 追加 thermasim 生成参数 schema（去重 import）**

将 `thermasim/api/schemas.py` 中 `CitySpec`/`ZoneSpec`/`TemporalSpec`/`EnergySpec`/
`TechMixSpec`/`GenerationParams` 六个类 + 其 `to_pipeline_dict` 方法追加到
`orchestration/api/schemas.py` 末尾（`pydantic`/`to_camel`/`ConfigDict` import 已存在则复用；`Any` 需要则补 `from typing import Any`）。类名与 thermanexus schemas 无冲突（审查实证）。然后：

```bash
git rm thermasim/api/schemas.py
```

- [ ] **Step 3: 验证合并后 schemas 可导入**

```bash
uv run python -c "
from orchestration.api.schemas import GenerationParams, OptimizeRequest, ForgeResponse
p = GenerationParams()
print('schemas merged OK:', p.city.name, bool(p.zones is not None))
"
```

Expected: `schemas merged OK: Beijing True`

- [ ] **Step 4: 提交**

```bash
git add -A
git commit -m "refactor(orchestration): api/schemas.py 合并——thermanexus + thermasim 生成参数（camelCase 契约不变）"
```

---

### Task 7: 14 组路由平移（git mv + import 前缀替换）

**Files:**
- Move: `thermanexus/api/routes/*.py`（compare、compose、diagnostics、forge、hydraulic、llm、mpc、network、operation、optimize、pareto、scenario、sensitivity、validate + `_paths.py`）→ `orchestration/api/routes/`
- Modify: 所有平移文件的 import 前缀

- [ ] **Step 1: git mv 全部路由**

```bash
cd /home/ZWZ/ZWZ/CP-202611
git mv thermanexus/api/routes/_paths.py orchestration/api/routes/_paths.py
for f in compare compose diagnostics forge hydraulic llm mpc network operation optimize pareto scenario sensitivity validate; do
  git mv "thermanexus/api/routes/$f.py" "orchestration/api/routes/$f.py"
done
```

- [ ] **Step 2: 批量替换 import 前缀**

```bash
find orchestration/api/routes -name "*.py" -exec sed -i \
  -e 's/from thermanexus\.api\.routes\._paths/from orchestration.api.routes._paths/g' \
  -e 's/from thermanexus\.api\.schemas/from orchestration.api.schemas/g' \
  -e 's/from thermanexus\.api\.thermasim_client/from orchestration.backends.thermasim/g' \
  -e 's/from thermanexus\.orchestration\.assemble/from orchestration.core.assemble/g' \
  -e 's/from thermanexus\.orchestration\.mpc_closed_loop/from orchestration.core.closed_loop/g' \
  -e 's/from thermanexus\.orchestration import/from orchestration.core import/g' \
  {} +
grep -rn "thermanexus\.api\|thermanexus\.orchestration" orchestration/api/routes/ || echo "no stale thermanexus.api/orchestration imports"
```

Expected: `no stale thermanexus.api/orchestration imports`（`thermanexus.control.*`、`thermanexus.data.*`、`thermanexus.optimization.*`、`thermanexus.analysis.*`、`thermanexus.forge.*` 等库 import 保留）

- [ ] **Step 3: 冒烟——模块语法可导入（TestClient 全量在 T10）**

```bash
uv run python -c "
import importlib
for m in ['compare','compose','diagnostics','forge','hydraulic','llm','mpc','network','operation','optimize','pareto','scenario','sensitivity','validate']:
    importlib.import_module(f'orchestration.api.routes.{m}')
print('14 routes import OK')
"
```

Expected: `14 routes import OK`

- [ ] **Step 4: 提交**

```bash
git add -A
git commit -m "refactor(orchestration): 14 组路由平移 + import 前缀替换（端点路径不变）"
```

---

### Task 8: main.py + simulate.py（唯一后端 app）

**Files:**
- Move: `thermanexus/api/main.py` → `orchestration/api/main.py`（重写）
- Create: `orchestration/api/routes/simulate.py`

- [ ] **Step 1: 写 simulate.py（thermasim 三端点并入，in-process）**

```python
"""orchestration.api.routes.simulate — thermasim 端点并入（in-process 引擎）。

/health 由 main.py 提供（原 thermasim /health 并入，不重复注册）。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from contracts import ControlCommand, Observation
from contracts.boundary import GeneratedScenario
from thermasim.generation.pipeline import run_generation_pipeline

from orchestration.api.schemas import GenerationParams, SimulateInitRequest
from orchestration.backends.thermasim import SimulateEngineState, build_engine

router = APIRouter()


@router.post("/scenario/generate", response_model=GeneratedScenario)
def generate_scenario_endpoint(params: GenerationParams) -> GeneratedScenario:
    """Generate a synthetic heating scenario from city-level parameters。

    同步 def——run_generation_pipeline 由 FastAPI 线程池承载（原 thermasim
    服务行为等价）。
    """
    result = run_generation_pipeline(params.to_pipeline_dict())
    return GeneratedScenario(**result)


@router.post("/simulate/init", response_model=Observation)
def simulate_init(body: SimulateInitRequest) -> Observation:
    """初始化引擎 + 72h 预热（in-process 单槽，语义同旧 thermasim 服务）。"""
    try:
        engine = build_engine(
            city=body.city,
            scenario_id=body.scenario_id,
            weather_profile=body.weather,
            dt_min=body.dt_min,
            random_seed=body.random_seed,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    SimulateEngineState.engine = engine
    return engine.warm_up(hours=72.0)


@router.post("/simulate/step", response_model=Observation)
def simulate_step(command: ControlCommand) -> Observation:
    """推进仿真一步（单槽引擎，未 init → 400，同旧语义）。"""
    engine = SimulateEngineState.engine
    if engine is None:
        raise HTTPException(
            status_code=400,
            detail="Not initialized. Call /simulate/init first.",
        )
    return engine.step(command)
```

- [ ] **Step 2: `SimulateInitRequest` 从旧 server.py 迁入 schemas.py**

将 `thermasim/api/server.py` 的 `SimulateInitRequest` 类（含 alias_generator
to_camel）追加到 `orchestration/api/schemas.py`。然后删除 `thermasim/api/server.py`
（连同 `_default_pipeline_params`——已并入 backends/thermasim.py）：

```bash
git rm thermasim/api/server.py
```

- [ ] **Step 3: 重写 main.py（唯一后端 app）**

```python
"""orchestration.api.main — 唯一后端 FastAPI 应用（编排层 HTTP 壳）。

前端只接入本服务（:8002）。所有计算委托 core/ + thermanexus/ + thermasim/。
"""

from __future__ import annotations

import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Startup: load ONNX models. Shutdown: release sessions.

    ONNX model absence does not block startup — LP fallback is always available.
    """
    app.state.forecast_session = None
    app.state.policy_session = None

    try:
        import onnxruntime as ort
    except ModuleNotFoundError:
        app.state.forecast_session = None
        app.state.policy_session = None
    else:
        model_dir = os.environ.get("THERMANEXUS_MODEL_DIR", "./models/")
        forecast_path = os.path.join(model_dir, "load_forecast.onnx")
        policy_path = os.path.join(model_dir, "mpc_policy.onnx")

        if os.path.isfile(forecast_path):
            app.state.forecast_session = ort.InferenceSession(forecast_path)
        if os.path.isfile(policy_path):
            app.state.policy_session = ort.InferenceSession(policy_path)

    yield

    # Release ONNX sessions on shutdown
    del app.state.forecast_session
    del app.state.policy_session


app = FastAPI(
    title="ThermaNexus Orchestration API",
    version="0.1.0",
    description="城镇供热源网荷储自适应规划寻优平台 — 唯一后端服务（编排层）",
    lifespan=lifespan,
)

# CORS: allow Next.js dev server
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register routers（compose/forge 先于 scenario 参数化路由——原 main.py 顺序）
from orchestration.api.routes.compare import router as compare_router  # noqa: E402
from orchestration.api.routes.compose import router as compose_router  # noqa: E402
from orchestration.api.routes.diagnostics import router as diagnostics_router  # noqa: E402
from orchestration.api.routes.forge import router as forge_router  # noqa: E402
from orchestration.api.routes.hydraulic import router as hydraulic_router  # noqa: E402
from orchestration.api.routes.llm import router as llm_router  # noqa: E402
from orchestration.api.routes.mpc import router as mpc_router  # noqa: E402
from orchestration.api.routes.network import router as network_router  # noqa: E402
from orchestration.api.routes.operation import router as operation_router  # noqa: E402
from orchestration.api.routes.optimize import router as optimize_router  # noqa: E402
from orchestration.api.routes.pareto import router as pareto_router  # noqa: E402
from orchestration.api.routes.scenario import router as scenario_router  # noqa: E402
from orchestration.api.routes.sensitivity import router as sensitivity_router  # noqa: E402
from orchestration.api.routes.simulate import router as simulate_router  # noqa: E402
from orchestration.api.routes.validate import router as validate_router  # noqa: E402

app.include_router(compose_router)
app.include_router(forge_router)
app.include_router(compare_router)
app.include_router(diagnostics_router)
app.include_router(hydraulic_router, prefix="/hydraulic", tags=["hydraulic"])
app.include_router(scenario_router)
app.include_router(optimize_router)
app.include_router(operation_router)
app.include_router(pareto_router)
app.include_router(sensitivity_router)
app.include_router(mpc_router)
app.include_router(network_router)
app.include_router(llm_router)
app.include_router(simulate_router)
app.include_router(validate_router, prefix="/validate", tags=["validate"])


@app.get("/health")
async def health() -> dict[str, str]:
    """Health check — returns ok if the server is running."""
    return {"status": "ok"}
```

删除旧 main.py：`git rm thermanexus/api/main.py`

- [ ] **Step 4: 冒烟——app 可导入、路由已注册**

```bash
uv run python -c "
from orchestration.api.main import app
paths = sorted({r.path for r in app.routes if hasattr(r, 'path')})
print('routes:', len(paths))
assert '/simulate/init' in paths and '/simulate/step' in paths and '/scenario/generate' in paths
assert '/pipeline/run' not in paths  # M3 再加
print('main OK')
"
```

Expected: `main OK`（含 `/simulate/init`、`/simulate/step`、`/scenario/generate`）

- [ ] **Step 5: 提交**

```bash
git add -A
git commit -m "feat(orchestration): 唯一后端 app + simulate 三端点并入（in-process 引擎，路径不变）"
```

---

### Task 9: mpc.py thermasim 模式改造

**Files:**
- Modify: `orchestration/api/routes/mpc.py`（thermasim 模式 import + 异常映射）

- [ ] **Step 1: import 修正（T7 的 sed 已改 `thermasim_client` → `backends.thermasim`），改为新符号集**

`orchestration/api/routes/mpc.py` 中 `_run_mpc_thermasim_pipeline`（原 287-289 行附近）当前是：

```python
    from orchestration.backends.thermasim import ThermasimBackend
    from orchestration.core.assemble import assemble_closed_loop_inputs
    from orchestration.core.closed_loop import run_mpc_closed_loop
```

保持这三行。**删除**文件顶部对 `ThermasimUnavailableError` 的引用（该符号随
thermasim_client.py 删除而消失——T11 删）及 503 映射：in-process 下无
「不可达」；`FileNotFoundError`（缺场景/derived）→ 404 已由 `_ensure_derived_with_solve`
原样穿透；`EngineNotInitializedError` 在闭环路径不会发生（backend 自 init）。

- [ ] **Step 2: 检查并修正 503 映射残留**

```bash
grep -n "ThermasimUnavailableError\|status_code=503" orchestration/api/routes/mpc.py
```

Expected: 无输出（若有残留，删除对应 try/except 块——in-process 无 HTTP 不可达语义）

- [ ] **Step 3: 验证模块可导入**

```bash
uv run python -c "import orchestration.api.routes.mpc; print('mpc route OK')"
```

Expected: `mpc route OK`

- [ ] **Step 4: 提交**

```bash
git add -A
git commit -m "refactor(orchestration): mpc 路由 thermasim 模式改 in-process backend——删除 HTTP 不可达 503 映射"
```

---

### Task 10: api 测试迁移

**Files:**
- Move: `tests/test_api*.py`（8 个）→ `orchestration/tests/`
- Move: `tests/test_api/`（8 个）→ `orchestration/tests/`
- Move: `tests/test_thermasim/test_api_generate.py`、`test_api_simulate.py` → `orchestration/tests/`
- Rewrite: `tests/test_thermasim_client.py` → `orchestration/tests/test_backends_http_removed.py`（HTTP 客户端已删，重写为 in-process 断言）
- Modify: `tests/test_scenario_builder.py`（3 处 `thermanexus.api.routes.optimize` import）

- [ ] **Step 1: git mv 全部 api 测试 + import 前缀替换**

```bash
cd /home/ZWZ/ZWZ/CP-202611
for f in test_api.py test_api_health.py test_api_llm.py test_api_mpc.py test_api_operation.py test_api_optimize.py test_api_pareto.py test_api_scenario.py; do
  git mv "tests/$f" "orchestration/tests/$f"
done
git mv tests/test_api/network.py orchestration/tests/test_network.py
git mv tests/test_api/diagnostics_api.py orchestration/tests/test_diagnostics_api.py
git mv tests/test_api/hydraulic.py orchestration/tests/test_hydraulic.py
git mv tests/test_api/hydraulic_stream.py orchestration/tests/test_hydraulic_stream.py
git mv tests/test_api/compare.py orchestration/tests/test_compare.py
git mv tests/test_api/sensitivity.py orchestration/tests/test_sensitivity_api.py
git mv tests/test_api/forge.py orchestration/tests/test_forge_api.py
git mv tests/test_api/validate.py orchestration/tests/test_validate_api.py
git mv tests/test_thermasim/test_api_generate.py orchestration/tests/test_api_generate.py
git mv tests/test_thermasim/test_api_simulate.py orchestration/tests/test_api_simulate.py

find orchestration/tests -name "*.py" -exec sed -i \
  -e 's/from thermanexus\.api\.routes\._paths/from orchestration.api.routes._paths/g' \
  -e 's/from thermanexus\.api\.routes\.optimize/from orchestration.api.routes.optimize/g' \
  -e 's/from thermanexus\.api\.schemas/from orchestration.api.schemas/g' \
  -e 's/from thermanexus\.api\.thermasim_client/from orchestration.backends.thermasim/g' \
  -e 's/from thermanexus\.api import/from orchestration.api import/g' \
  -e 's/from thermanexus\.orchestration\.assemble/from orchestration.core.assemble/g' \
  -e 's/from thermanexus\.orchestration\.mpc_closed_loop/from orchestration.core.closed_loop/g' \
  -e 's/from thermasim\.api import/from orchestration.api import/g' \
  -e 's/from thermasim\.api\.schemas import/from orchestration.api.schemas import/g' \
  -e 's/from thermasim\.api\.server import/from orchestration.api.routes.simulate import/g' \
  {} +
rmdir tests/test_api tests/test_thermasim 2>/dev/null || true
```

- [ ] **Step 2: test_scenario_builder.py 的 3 处 api import 改前缀**

```bash
sed -i 's/from thermanexus\.api\.routes\.optimize import/from orchestration.api.routes.optimize import/g' tests/test_scenario_builder.py
grep -n "orchestration.api" tests/test_scenario_builder.py
```

Expected: 3 行 `from orchestration.api.routes.optimize import ...`

- [ ] **Step 3: 重写 test_thermasim_client.py（HTTP 客户端已删 → 移除/改 in-process）**

旧文件 `tests/test_thermasim_client.py` 用 httpx MockTransport 测 HTTP 客户端——该
客户端已不存在，**删除**：

```bash
git rm tests/test_thermasim_client.py
```

in-process backend 的覆盖已由 T3 的 `test_backends_thermasim.py` 提供；HTTP 语义
（camelCase 请求体、异常映射）由 `test_api_simulate.py`（TestClient 走真实端点）
覆盖——确认其存在且跑绿。

- [ ] **Step 4: 全量迁移测试跑绿**

```bash
uv run pytest orchestration/tests/ -q
```

Expected: 全绿。若个别失败，逐项检查：
- import 残留 `thermanexus.api`/`thermasim.api`（grep 再修）
- TestClient 现在指向 `orchestration.api.main:app`（把测试中 `from thermanexus.api.main import app` 改为 `from orchestration.api.main import app`——Step 1 sed 未覆盖此模式，手动补）

```bash
grep -rn "thermanexus\.api\.main\|thermasim\.api" orchestration/tests/ || echo clean
sed -i 's/from thermanexus\.api\.main import/from orchestration.api.main import/g' orchestration/tests/*.py
```

- [ ] **Step 5: 提交**

```bash
git add -A
git commit -m "test(orchestration): api 测试全量迁移至顶级包（HTTP 客户端测试删除，in-process 覆盖由 T3 提供）"
```

---

### Task 11: 删除 thermanexus/api + thermasim/api + 冒烟验证

**Files:**
- Delete: `thermanexus/api/`（main.py 已删、routes 已迁、schemas 已迁、剩余 thermasim_client.py + __init__.py + CLAUDE.md）
- Delete: `thermasim/api/`（server.py 已删、schemas.py 已删、scenario_paths.py 已迁、剩余 __init__.py + CLAUDE.md）

- [ ] **Step 1: 删除目录**

```bash
cd /home/ZWZ/ZWZ/CP-202611
git rm -r thermanexus/api
git rm -r thermasim/api
```

- [ ] **Step 2: 全局残留检查**

```bash
grep -rn "thermanexus\.api\|thermasim\.api" --include="*.py" . | grep -v __pycache__ | grep -v .venv | grep -v "orchestration.api" || echo "no stale api imports"
grep -rn "thermanexus/api\|thermasim/api" --include="*.py" --include="*.md" --include="*.toml" --include="*.sh" . | grep -v __pycache__ | grep -v .venv | grep -v docs/superpowers || echo "no stale path references"
```

Expected: `no stale api imports`（docs/superpowers 下的 spec/plan 引用除外——历史文档不改）

- [ ] **Step 3: uvicorn 冒烟——全部端点路径不变**

```bash
uv run uvicorn orchestration.api.main:app --port 8002 &
sleep 4
curl -s http://localhost:8002/health
curl -s -X POST http://localhost:8002/simulate/init -H 'Content-Type: application/json' -d '{"weather": {"timesteps": [0], "TAmbient": [0.0], "GHI": [0.0], "wind_speed": [1.0]}, "dtMin": 60}' -o /dev/null -w '%{http_code}\n'
curl -s http://localhost:8002/scenario | head -c 200
curl -s -o /dev/null -w '%{http_code}\n' http://localhost:8002/openapi.json
kill %1
```

Expected: `{"status":"ok"}`、200、场景列表 JSON、200（端点路径与旧 8000/8001 一致）

- [ ] **Step 4: 全量测试（排除慢标记）**

```bash
uv run pytest -q -m "not slow"
```

Expected: 全绿（含迁移后的 api 测试 + 库测试；cov 覆盖 orchestration）

- [ ] **Step 5: 提交**

```bash
git add -A
git commit -m "refactor(platform): 删除 thermanexus/api 与 thermasim/api——orchestration 成为唯一后端（端点路径不变，冒烟通过）"
```

**M2 完成** —— 里程碑验证：唯一 app 冒烟、15+4 端点路径全对、全量测试绿、两个 api/
目录已删。

---

## M3 Pipeline

### Task 12: core/diagnostics.py — 无解诊断（TDD）

**Files:**
- Create: `orchestration/core/diagnostics.py`
- Test: `orchestration/tests/test_diagnostics.py`

背景：现有「投资 LP 无解诊断」逻辑在 `orchestration/api/routes/optimize.py`（原
`436056d` 雏形，`run_full_optimize_pipeline` 内）。本任务先读其实现，抽为
core 纯函数（pipeline 与路由共用），输出 shape 不变。

- [ ] **Step 1: 阅读现有无解诊断实现**

```bash
grep -n "infeasible\|无解\|diagnos" orchestration/api/routes/optimize.py
```

定位现有诊断代码段，理解其输出字段（冲突约束 + 建议文案）。

- [ ] **Step 2: 写失败测试**

```python
"""orchestration.core.diagnostics — 无解诊断测试。"""

from __future__ import annotations

import pytest

from orchestration.core.diagnostics import InfeasibleDiagnosis, diagnose_infeasible


def test_diagnose_infeasible_budget_carbon_conflict() -> None:
    """碳排上限 + 投资预算冲突 → 冲突描述与可操作建议。"""
    diag = diagnose_infeasible(
        stage="investment",
        conflict_hints=["budget", "carbon_cap"],
    )
    assert diag.status == "infeasible"
    assert diag.conflict
    assert "预算" in diag.suggestion or "碳" in diag.suggestion
    assert diag.suggestion  # 非空建议


def test_diagnose_infeasible_source_capacity() -> None:
    """热源容量不足 → 针对性建议。"""
    diag = diagnose_infeasible(
        stage="investment",
        conflict_hints=["source_capacity"],
    )
    assert "热源" in diag.conflict
    assert diag.suggestion


def test_diagnose_infeasible_unknown_hints() -> None:
    """未知冲突线索 → 通用降级建议，不崩溃。"""
    diag = diagnose_infeasible(stage="investment", conflict_hints=[])
    assert diag.status == "infeasible"
    assert diag.suggestion
```

- [ ] **Step 3: 运行确认失败**

Run: `uv run pytest orchestration/tests/test_diagnostics.py -v`
Expected: FAIL（ModuleNotFoundError）

- [ ] **Step 4: 实现 core/diagnostics.py**

```python
"""orchestration.core.diagnostics — LP 无解诊断与可操作建议（spec §4 ⑥）。

从现有 optimize 路由的「投资 LP 无解诊断」提升为正式能力（commit 436056d
雏形），输出 shape 保持兼容：status + conflict + suggestion。
"""

from __future__ import annotations

from dataclasses import dataclass

_CONFLICT_HINTS = {
    "budget": "投资预算约束",
    "carbon_cap": "碳排上限约束",
    "source_capacity": "热源容量约束",
    "demand_peak": "峰值负荷约束",
    "pipe_flow": "管网输送能力约束",
}

_SUGGESTIONS = {
    "budget": "建议提高投资预算，或削减候选源规模/改用更经济的技术组合",
    "carbon_cap": "建议提高碳预算，或引入绿电/生物质等低碳源（成本上升）",
    "source_capacity": "建议引入更多热源候选，或考虑需求侧响应降低峰值负荷",
    "demand_peak": "建议降低设计热指标或增加热源总容量（峰值不足 70% 时优先加源）",
    "pipe_flow": "建议放大关键管段管径或增加并联管路",
}


@dataclass
class InfeasibleDiagnosis:
    """无解诊断结果。"""

    status: str = "infeasible"
    conflict: str = ""       # 冲突约束组描述
    suggestion: str = ""     # 可操作建议
    detail: str | None = None


def diagnose_infeasible(
    stage: str,
    conflict_hints: list[str],
    detail: str | None = None,
) -> InfeasibleDiagnosis:
    """从冲突线索生成诊断与建议。

    Parameters
    ----------
    stage : str
        失败阶段名（investment/operation/…）。
    conflict_hints : list[str]
        冲突约束线索（求解器/路由层提取的约束组键）。
    detail : str or None
        原始求解器消息（透传展示）。

    Returns
    -------
    InfeasibleDiagnosis
        status 恒 "infeasible"；conflict 为约束组描述；suggestion 为建议。
    """
    known = [h for h in conflict_hints if h in _CONFLICT_HINTS]
    conflict = "、".join(_CONFLICT_HINTS[h] for h in known) or "未知约束组合"
    if known:
        suggestion = "；".join(_SUGGESTIONS[h] for h in known)
    else:
        suggestion = "建议先检查边界条件：需求侧负荷与候选热源容量是否匹配，" \
                     "或逐条松弛硬约束定位冲突源"
    return InfeasibleDiagnosis(
        status="infeasible",
        conflict=conflict,
        suggestion=suggestion,
        detail=detail,
    )
```

- [ ] **Step 5: 运行确认通过**

Run: `uv run pytest orchestration/tests/test_diagnostics.py -v`
Expected: 3 passed

- [ ] **Step 6: 接入现有路由——optimize.py 的无解分支改调 diagnose_infeasible**

把 `orchestration/api/routes/optimize.py` 中现有的无解处理段（Step 1 定位的）改为：
提取冲突 hints 后调用 `diagnose_infeasible(stage="investment", conflict_hints=...)`，
响应消息用其 `suggestion`（保持对外响应 shape 不变——旧字段名若被 frontend 消费，
逐字段映射，不删字段）。跑原有优化测试确认无回归：

```bash
uv run pytest orchestration/tests/test_api_optimize.py -q
```

- [ ] **Step 7: 提交**

```bash
git add -A
git commit -m "feat(orchestration): core/diagnostics 无解诊断正式化——路由无解分支接入（TDD）"
```

---

### Task 13: core/planning.py — 流程函数下沉

**Files:**
- Create: `orchestration/core/planning.py`
- Modify: `orchestration/api/routes/optimize.py`、`pareto.py`、`sensitivity.py`（改为薄壳）

目标：把三个路由中的「流程函数」下沉 core，pipeline 与路由复用同实现（spec §4
「每阶段独立函数」）。**只搬家不改行为**（实施注意第 2 条）。

- [ ] **Step 1: 提取 run_full_optimize_pipeline → core/planning.py**

将 `orchestration/api/routes/optimize.py` 的 `run_full_optimize_pipeline`（259-300
行附近）及其依赖的私有 helper（`_detect_renewable_source_ids`、
`_estimate_total_emissions`、`_to_sankey_flows`、`_build_result_dict`、
`_detect_renewable_source_ids` 等）整体移入 `orchestration/core/planning.py`
（import 前缀同前 sed 规则），签名不变：

```python
def run_full_optimize_pipeline(
    scenario_id: str, scenario_path: Path
) -> dict[str, Any]: ...
```

`optimize.py` 改 `from orchestration.core.planning import run_full_optimize_pipeline`
（连同其他 helper 一起 import 或保持延迟 import）。

- [ ] **Step 2: 提取 pareto 流程 → core/planning.py**

`_run_pareto_pipeline`（pareto.py 22-58 行附近）移入 `core/planning.py`，签名不变：

```python
def run_pareto_pipeline(scenario_id: str, n_points: int) -> dict[str, Any]: ...
```

`pareto.py` 改 import + 端点保持薄壳。

- [ ] **Step 3: 提取 sensitivity 流程 → core/planning.py**

`routes/sensitivity.py` 的 `_set_dotted`/`_param_path_valid`/`_build_solve_fn` 及其
`parametric_sweep` 调用段移入 `core/planning.py`（签名：`run_sensitivity_sweep(
scenario_id, param_path, values, ...)`，输出 dict shape 不变）；`sensitivity.py`
端点改调 core。

- [ ] **Step 4: 验证无回归**

```bash
uv run pytest orchestration/tests/test_api_optimize.py orchestration/tests/test_api_pareto.py orchestration/tests/test_sensitivity_api.py orchestration/tests/test_compare.py -q
```

Expected: 全绿（行为零变化——纯移动）

- [ ] **Step 5: 提交**

```bash
git add -A
git commit -m "refactor(orchestration): core/planning 流程函数下沉——optimize/pareto/sensitivity 路由薄壳化（行为不变）"
```

---

### Task 14: core/pipeline.py — 显式阶段编排（TDD）

**Files:**
- Create: `orchestration/core/pipeline.py`
- Test: `orchestration/tests/test_pipeline.py`

- [ ] **Step 1: 写失败测试**

```python
"""orchestration.core.pipeline — 显式决策流程编排测试。"""

from __future__ import annotations

import pytest

from orchestration.core.pipeline import (
    PipelineRun,
    PipelineStages,
    StageResult,
    run_pipeline,
    stage_investment,
)


class FakeArtifact:
    """假产物：可序列化为 dict（模拟落盘文件）。"""

    def __init__(self, **fields) -> None:
        self._fields = fields

    def to_dict(self) -> dict:
        return self._fields


def test_stage_investment_ok(tmp_path, monkeypatch) -> None:
    """投资阶段：调 run_full_optimize_pipeline + 落盘 investment_{id}.json。"""
    called = {}

    def fake_pipeline(scenario_id, scenario_path):
        called["sid"] = scenario_id
        return {"status": "ok", "objective": 100.0}

    monkeypatch.setattr(
        "orchestration.core.pipeline.run_full_optimize_pipeline", fake_pipeline
    )
    (tmp_path / "scenario.json").write_text("{}", encoding="utf-8")

    result = stage_investment("s1", scenario_path=tmp_path / "scenario.json")
    assert called["sid"] == "s1"
    assert result.status == "ok"
    assert (tmp_path / "results" / "investment_s1.json").is_file()


def test_stage_investment_infeasible(tmp_path, monkeypatch) -> None:
    """投资阶段无解 → status=infeasible，走诊断。"""
    from orchestration.core.diagnostics import InfeasibleDiagnosis

    monkeypatch.setattr(
        "orchestration.core.pipeline.run_full_optimize_pipeline",
        lambda sid, sp: {"status": "infeasible"},
    )
    (tmp_path / "scenario.json").write_text("{}", encoding="utf-8")

    result = stage_investment("s1", scenario_path=tmp_path / "scenario.json")
    assert result.status == "infeasible"
    assert result.message  # 诊断建议非空


def test_run_pipeline_stage_order_and_skip(monkeypatch) -> None:
    """默认阶段序列：investment→operation→materialize；closed_loop/sensitivity 关闭时 skipped。"""
    calls: list[str] = []
    for name in ("investment", "operation", "materialize"):
        monkeypatch.setattr(
            f"orchestration.core.pipeline.stage_{name}",
            lambda sid, **kw, _n=name: (calls.append(_n)
                                        or StageResult(_n, "ok")),
        )
    run = run_pipeline("s1", PipelineStages(closed_loop=False, sensitivity=False))
    assert run.status == "done"
    assert calls == ["investment", "operation", "materialize"]
    assert run.stages["closed_loop"].status == "skipped"
    assert run.stages["sensitivity"].status == "skipped"
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest orchestration/tests/test_pipeline.py -v`
Expected: FAIL（ModuleNotFoundError）

- [ ] **Step 3: 实现 core/pipeline.py**

```python
"""orchestration.core.pipeline — 显式决策流程编排（spec §4）。

阶段序列：investment → operation → materialize → closed_loop（可选）→
sensitivity/pareto（可选）。任一阶段无解 → 诊断（core/diagnostics）。
产物落盘 data/derived/{scenario_id}/results/。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from orchestration.core.diagnostics import diagnose_infeasible
from orchestration.core.planning import run_full_optimize_pipeline

STAGE_ORDER = ("investment", "operation", "materialize", "closed_loop", "sensitivity", "pareto")


@dataclass
class PipelineStages:
    """阶段开关（/pipeline/run 请求体）。"""

    closed_loop: bool = False
    sensitivity: bool = False
    pareto: bool = False


@dataclass
class StageResult:
    """单阶段结果。"""

    stage: str
    status: str = "pending"  # pending | running | ok | skipped | infeasible | failed
    artifacts: dict[str, str] = field(default_factory=dict)
    message: str | None = None


@dataclass
class PipelineRun:
    """一次 pipeline 运行记录（内存态，/pipeline/status 轮询）。"""

    run_id: str
    scenario_id: str
    status: str = "running"  # running | done | failed
    stages: dict[str, StageResult] = field(default_factory=dict)
    error: str | None = None


def _derived_dir(scenario_id: str) -> Path:
    import os

    root = os.environ.get("THERMANEXUS_CONFIG_DIR", "data/derived")
    return Path(root) / scenario_id


def _results_dir(scenario_id: str) -> Path:
    d = _derived_dir(scenario_id)
    (d / "results").mkdir(parents=True, exist_ok=True)
    return d / "results"


def _write_artifact(scenario_id: str, name: str, payload: dict[str, Any]) -> str:
    path = _results_dir(scenario_id) / name
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(path)


def stage_investment(scenario_id: str, scenario_path: Path) -> StageResult:
    """阶段①投资 LP：run_full_optimize_pipeline + 落盘。"""
    result = run_full_optimize_pipeline(scenario_id, scenario_path=scenario_path)
    status = result.get("status")
    if status not in ("ok", "optimal"):
        diag = diagnose_infeasible("investment", conflict_hints=result.get("conflict_hints", []))
        return StageResult("investment", "infeasible", message=f"{diag.conflict}：{diag.suggestion}")
    artifact = _write_artifact(scenario_id, f"investment_{scenario_id}.json", result)
    return StageResult("investment", "ok", artifacts={"investment": artifact})


def stage_operation(scenario_id: str) -> StageResult:
    """阶段②运行 LP：build_operation_model + solve + 落盘（consumes 投资解）。"""
    # 实现：延迟 import thermanexus.optimization.operation/solver，
    # 复用 operation 路由的现有流程（M2 搬迁后位于 orchestration/api/routes/operation.py，
    # 若其核心仍在路由，按 T13 模式下沉；此处实现对齐后填充）
    raise NotImplementedError  # T13 完成后按 operation 路由流程填充


def stage_materialize(scenario_id: str, derived_dir: Path) -> StageResult:
    """阶段③derived 物化：懒物化（缺失→投资解+scenario 写盘）。"""
    from orchestration.core.assemble import ensure_derived

    try:
        import json as _json

        from contracts import ScenarioModel

        scenario_file = derived_dir / "scenario.json"
        scenario = ScenarioModel.model_validate(
            _json.loads(scenario_file.read_text(encoding="utf-8"))
        )
        ensure_derived(scenario, derived_dir)
    except FileNotFoundError as exc:
        return StageResult("materialize", "failed", message=str(exc))
    return StageResult("materialize", "ok", artifacts={"derived": str(derived_dir)})


def stage_closed_loop(scenario_id: str, n_steps: int, mode: str = "lp") -> StageResult:
    """阶段④MPC 闭环仿真（可选）。"""
    # 实现：延迟 import orchestration.core.closed_loop / backends.thermasim，
    # 复用 mpc 路由的 _run_mpc_thermasim_pipeline 流程（T9 后已 in-process）
    raise NotImplementedError  # 实现对齐 mpc 路由流程后填充


def run_pipeline(
    scenario_id: str,
    stages: PipelineStages,
    *,
    n_steps: int = 24,
    mode: str = "lp",
) -> PipelineRun:
    """按 STAGE_ORDER 执行启用的阶段；任一 infeasible/failed 中止。"""
    run = PipelineRun(run_id=f"pipe_{scenario_id}", scenario_id=scenario_id)
    run.stages = {name: StageResult(name) for name in STAGE_ORDER}
    derived_dir = _derived_dir(scenario_id)

    for name in STAGE_ORDER:
        if name == "closed_loop" and not stages.closed_loop:
            run.stages[name].status = "skipped"
            continue
        if name == "sensitivity" and not stages.sensitivity:
            run.stages[name].status = "skipped"
            continue
        if name == "pareto" and not stages.pareto:
            run.stages[name].status = "skipped"
            continue
        run.stages[name].status = "running"
        try:
            if name == "investment":
                result = stage_investment(scenario_id, derived_dir / "scenario.json")
            elif name == "operation":
                result = stage_operation(scenario_id)
            elif name == "materialize":
                result = stage_materialize(scenario_id, derived_dir)
            elif name == "closed_loop":
                result = stage_closed_loop(scenario_id, n_steps, mode)
            elif name == "sensitivity":
                result = stage_sensitivity(scenario_id)
            else:  # pareto
                result = stage_pareto(scenario_id)
        except Exception as exc:  # noqa: BLE001 —— 阶段失败不中断整体运行记录
            result = StageResult(name, "failed", message=str(exc))
        run.stages[name] = result
        if result.status in ("infeasible", "failed"):
            run.status = "failed"
            run.error = f"{name}: {result.message}"
            return run

    run.status = "done"
    return run


def stage_sensitivity(scenario_id: str) -> StageResult:
    """阶段⑤敏感性（可选）：core/planning.run_sensitivity_sweep。"""
    raise NotImplementedError


def stage_pareto(scenario_id: str, n_points: int = 5) -> StageResult:
    """阶段⑥Pareto（可选）：core/planning.run_pareto_pipeline。"""
    raise NotImplementedError
```

- [ ] **Step 4: 运行确认通过**

Run: `uv run pytest orchestration/tests/test_pipeline.py -v`
Expected: 通过（`stage_investment`/`run_pipeline` 主路径 + 无解分支；`stage_operation`
等 NotImplementedError 待 T13/T16 补齐——测试不含这些阶段）

- [ ] **Step 5: 提交**

```bash
git add -A
git commit -m "feat(orchestration): core/pipeline 显式阶段编排——investment/materialize 落地，闭环/敏感性/Pareto 接线待 T16（TDD）"
```

---

### Task 15: /pipeline/run + /pipeline/status 端点（TDD）

**Files:**
- Create: `orchestration/api/routes/pipeline.py`
- Test: `orchestration/tests/test_api_pipeline.py`
- Modify: `orchestration/api/main.py`（注册 pipeline 路由）

- [ ] **Step 1: 写失败测试**

```python
"""orchestration.api.routes.pipeline — /pipeline/run 一键端点测试。"""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from orchestration.api.main import app
from orchestration.core.pipeline import PipelineRun, StageResult

client = TestClient(app)


def test_pipeline_run_returns_run_id() -> None:
    """POST /pipeline/run → 202 + run_id（后台任务启动）。"""
    resp = client.post(
        "/pipeline/run",
        json={"scenario_id": "missing-001", "stages": {}},
    )
    assert resp.status_code == 202
    body = resp.json()
    assert "runId" in body or "run_id" in body


def test_pipeline_status_missing_run_404() -> None:
    resp = client.get("/pipeline/status/nonexistent")
    assert resp.status_code == 404


def test_pipeline_status_reports_progress() -> None:
    """run 后 status 可轮询（后台任务进行中/已终态）。"""
    resp = client.post("/pipeline/run", json={"scenario_id": "missing-001", "stages": {}})
    run_id = resp.json()["run_id"]
    status = client.get(f"/pipeline/status/{run_id}")
    assert status.status_code == 200
    body = status.json()
    assert body["status"] in ("running", "done", "failed")
    assert "stages" in body
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest orchestration/tests/test_api_pipeline.py -v`
Expected: FAIL（404——路由未注册）

- [ ] **Step 3: 实现——core/pipeline.py 增加 `empty_stages`，再写 routes/pipeline.py**

先在 `orchestration/core/pipeline.py` 增加（同时让 `run_pipeline` 复用）：

```python
def empty_stages() -> dict[str, StageResult]:
    """构造 STAGE_ORDER 的 pending 阶段表（端点与 run_pipeline 共用）。"""
    return {name: StageResult(name) for name in STAGE_ORDER}
```

`run_pipeline` 内 `run.stages = {name: StageResult(name) for name in STAGE_ORDER}`
改为 `run.stages = empty_stages()`。

然后创建 `orchestration/api/routes/pipeline.py`：

```python
"""orchestration.api.routes.pipeline — 一键决策流程端点。

/pipeline/run 启动 asyncio 后台任务（LP 段 to_thread 由 core 内部处理），
/pipeline/status/{run_id} 轮询每阶段状态与产物路径。
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException

from orchestration.core.pipeline import (
    PipelineRun,
    PipelineStages,
    empty_stages,
    run_pipeline,
)

router = APIRouter()

# 内存运行记录（进程内；服务重启即失效——可接受的 MVP 语义）
_RUNS: dict[str, PipelineRun] = {}


@router.post("/pipeline/run", status_code=202)
async def pipeline_run(body: dict[str, Any]) -> dict[str, str]:
    """启动一键决策流程（后台任务），返回 run_id。"""
    scenario_id = str(body["scenario_id"])
    stages = PipelineStages(**body.get("stages", {}))
    run_id = f"pipe-{uuid.uuid4().hex[:12]}"
    run = PipelineRun(run_id=run_id, scenario_id=scenario_id, stages=empty_stages())
    _RUNS[run_id] = run

    async def _execute() -> None:
        result = await asyncio.to_thread(
            run_pipeline, scenario_id, stages, n_steps=int(body.get("n_steps", 24))
        )
        run.status = result.status
        run.stages = result.stages
        run.error = result.error

    asyncio.create_task(_execute())
    return {"run_id": run_id, "status": "running"}


@router.get("/pipeline/status/{run_id}")
async def pipeline_status(run_id: str) -> PipelineRun:
    """轮询运行状态：每阶段 status + 产物路径。"""
    run = _RUNS.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Unknown run_id: {run_id}")
    return run
```

- [ ] **Step 4: 注册路由到 main.py**

[orchestration/api/main.py](orchestration/api/main.py) 增加：

```python
from orchestration.api.routes.pipeline import router as pipeline_router  # noqa: E402
...
app.include_router(pipeline_router)
```

（注册在 simulate 之后、validate 之前均可——路径无冲突。）

- [ ] **Step 5: 运行确认通过**

Run: `uv run pytest orchestration/tests/test_api_pipeline.py -v`
Expected: 3 passed（后台任务在 missing-001 上会 failed——status 轮询仍 200，符合断言）

- [ ] **Step 6: 提交**

```bash
git add -A
git commit -m "feat(orchestration): /pipeline/run + /pipeline/status 一键端点——后台任务 + 轮询（TDD）"
```

---

### Task 16: Pipeline 剩余阶段补齐 + xian 端到端

**Files:**
- Modify: `orchestration/core/pipeline.py`（stage_operation / stage_closed_loop / stage_sensitivity / stage_pareto 实现）
- Test: `orchestration/tests/test_pipeline.py`（补齐测试）

- [ ] **Step 1: 实现 stage_operation**

对齐 `orchestration/api/routes/operation.py` 的现有流程（M2 已迁）：load 投资解 →
`build_operation_model` → `solve` → 落盘 `operation_{id}.json`。operation 路由若持有
流程函数，按 T13 模式下沉 `core/planning.py` 复用。无解 → 诊断。

- [ ] **Step 2: 实现 stage_closed_loop**

复用 `orchestration/api/routes/mpc.py` 的 `_run_mpc_thermasim_pipeline` 流程
（T9 后 in-process）：懒物化 derived → `assemble_closed_loop_inputs` →
`run_mpc_closed_loop`（ThermasimBackend in-process）→ 轨迹落盘
`closed_loop_{id}.json`。若 mpc 路由持有流程函数，下沉 `core/planning.py` 复用。

- [ ] **Step 3: 实现 stage_sensitivity / stage_pareto**

- sensitivity：调 `core/planning.run_sensitivity_sweep`（T13 已下沉）→ 落盘
  `sensitivity_{id}.json`
- pareto：调 `core/planning.run_pareto_pipeline` → 落盘 `pareto_{id}.json`

- [ ] **Step 4: 补齐 pipeline 测试（阶段开关 + 全链路中止语义）**

`orchestration/tests/test_pipeline.py` 增加：operation 无解 → run 中止 failed、
closed_loop 开 → 阶段执行、产物路径在 artifacts。

- [ ] **Step 5: xian 端到端（真实场景全流程）**

```bash
uv run python -c "
from orchestration.core.pipeline import PipelineStages, run_pipeline
run = run_pipeline('xian-001', PipelineStages(closed_loop=False), n_steps=24)
print(run.status, {k: v.status for k, v in run.stages.items()})
assert run.status == 'done'
"
```

Expected: `done {'investment': 'ok', 'operation': 'ok', 'materialize': 'ok', 'closed_loop': 'skipped', ...}`
（xian-001 场景若在库中缺失，先 `uv run python -m composer compose 西安` 生成；
投资 LP <20s + 运行 LP 30-120s——预期分钟级）

- [ ] **Step 6: 提交**

```bash
git add -A
git commit -m "feat(orchestration): pipeline 全阶段实现——operation/闭环/敏感性/Pareto 接线 + xian 端到端"
```

**M3 完成** —— 里程碑验证：/pipeline/run 端到端跑通 xian 场景、无解诊断生效、
pipeline 单测全绿。

---

## M4 接入收尾

### Task 17: frontend 单接入

**Files:**
- Modify: `frontend/next.config.ts`
- Modify: `frontend/lib/api.ts`
- Modify: `frontend/types/scenario.ts`（头部 stale 注释）

- [ ] **Step 1: next.config.ts 单代理**

```ts
import type { NextConfig } from "next";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8002";

const nextConfig: NextConfig = {
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `${API_URL}/:path*`,
      },
    ];
  },
};

export default nextConfig;
```

（删除 `SIM_API_URL` 与 `/api/sim` 分流。）

- [ ] **Step 2: lib/api.ts BASE 合并**

- `BASE_THERMANEXUS` → `BASE`（值仍 `"/api"`）；`BASE_THERMASIM` 删除
- 原 `BASE_THERMASIM` 的 4 个调用（`/health`、`/scenario/generate`、
  `/simulate/init`、`/simulate/step`）改 `BASE`
- `DIRECT_API` 默认值改 `http://localhost:8002`（保留绕代理直连语义，R5）：

```ts
const BASE = "/api";

/**
 * Heavy endpoints call the backend DIRECTLY, not through the Next rewrite:
 * the Next.js dev-server proxy has a hard 30s timeout and validate
 * (~40s) / compare (minutes) / pareto (n+2 solves) / diagnostics (~20s)
 * exceed it.  CORS already allows http://localhost:3000.  In production
 * set NEXT_PUBLIC_API_URL to the reachable backend origin.
 */
const DIRECT_API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8002";
```

- [ ] **Step 3: types/scenario.ts 头部注释修正**

[frontend/types/scenario.ts](frontend/types/scenario.ts) 第 1 行注释：
`mirroring thermanexus/config/models.py`（不存在的路径）→
`mirroring orchestration/api/schemas.py`

- [ ] **Step 4: 类型检查**

```bash
cd frontend && npx tsc --noEmit
```

Expected: 无错误

- [ ] **Step 5: 提交**

```bash
cd /home/ZWZ/ZWZ/CP-202611
git add -A
git commit -m "feat(frontend): 单接入 orchestration:8002——next.config 单代理 + api.ts BASE 合并 + DIRECT_API 改指"
```

---

### Task 18: start_dev.sh + pyproject 收尾

**Files:**
- Modify: `scripts/start_dev.sh`
- Modify: `pyproject.toml`（版本 bump 0.1.20 → 0.1.21）

- [ ] **Step 1: start_dev.sh 单后端**

```bash
#!/bin/bash
# 一键启动开发环境（orchestration + frontend）。
#
# 用法:
#   scripts/start_dev.sh            # 启动全部
#   scripts/start_dev.sh backend    # 只起后端
#   scripts/start_dev.sh frontend   # 只起前端
#
# orchestration API @ http://localhost:8002
# Next.js     dev  @ http://localhost:3000

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

TARGET="${1:-all}"

start_backend() {
    echo "[start_dev] Starting orchestration API (:8002)..."
    uv run uvicorn orchestration.api.main:app --reload --host 0.0.0.0 --port 8002 &
    echo "[start_dev] orchestration PID=$!"
}

start_frontend() {
    echo "[start_dev] Starting frontend (next dev :3000)..."
    (cd frontend && npm run dev) &
    echo "[start_dev] frontend PID=$!"
}

case "$TARGET" in
    backend)
        start_backend
        wait
        ;;
    frontend)
        start_frontend
        wait
        ;;
    all)
        start_backend
        start_frontend
        echo ""
        echo "========================================"
        echo "  orchestration API: http://localhost:8002"
        echo "  Next.js dev:       http://localhost:3000"
        echo "  API docs:          http://localhost:8002/docs"
        echo "========================================"
        echo ""
        echo "按 Ctrl+C 停止全部服务"
        wait
        ;;
    *)
        echo "用法: $0 [all|backend|frontend]"
        exit 1
        ;;
esac
```

- [ ] **Step 2: 版本 bump**

[pyproject.toml](pyproject.toml) `version = "0.1.20"` → `"0.1.21"`；同步
[frontend/package.json](frontend/package.json) version。

（web 依赖保持在根 `[project].dependencies`——实施注意第 1 条。）

- [ ] **Step 3: 提交**

```bash
git add -A
git commit -m "chore(dev): start_dev.sh 单后端 8002 + 版本 bump 0.1.21（orchestration 重构）"
```

---

### Task 19: 文档收尾（CLAUDE.md + 7 处端口改造面）

**Files:**
- Modify: `CLAUDE.md`（根）、`thermasim/CLAUDE.md`、`README.md`、`frontend/README.md`
- Modify: `docs/demo/demo-script.md`、`docs/tutorial/P8-project-toolchain.md`、`docs/design/architecture/infrastructure.md`、`docs/MODULE-BOUNDARIES.md`、`frontend/lib/CLAUDE.md`
- Delete: `thermanexus/api/CLAUDE.md`（目录已删，确认无残留引用）

- [ ] **Step 1: 根 CLAUDE.md 依赖图与规则重写**

- 依赖图：`orchestration/` 顶层节点（位于 thermanexus/thermasim 之后、frontend 之前），
  标注「唯一后端服务 :8002；import thermanexus + thermasim + contracts；core 零 HTTP」
- 硬规则更新：
  - 「thermanexus and thermasim communicate only via HTTP + shared contracts types」→
    「thermanexus 与 thermasim 互不 import，由 orchestration 进程内组合」
  - orchestration/api 依赖 orchestration/ + thermanexus + thermasim（薄壳）
- Dev Commands：`uv run uvicorn orchestration.api.main:app --reload`（:8002）；
  ruff/mypy/pdoc 命令均加 `orchestration/`
- Troubleshooting：端口表改 8002；「Scenario not found」「assemble_model_input」等
  条目中的 `thermanexus.api.routes` 路径引用改为 `orchestration.api.routes`
- Cross-stack contract：同步对象 `thermanexus/api/schemas.py` →
  `orchestration/api/schemas.py`
- 环境变量表：`LLM_API_KEY`/`LLM_API_BASE`/`LLM_MODEL` 描述随迁（说明由
  orchestration 服务读取，llm.py 现为 placeholder 无 httpx 依赖）

- [ ] **Step 2: thermasim/CLAUDE.md 纯库化**

- 「独立服务」表述改为「纯库（零 HTTP）——由 orchestration 进程内驱动」；
  模块清单删除 `api/server.py`、`api/schemas.py`；「与 thermanexus 的异构性」保留；
  启动命令删除

- [ ] **Step 3: 7 处端口/端点文档更新**

逐个 grep 替换（`grep -rn "8000\|8001\|thermanexus.api\|thermasim.api"` 于各文件），
把：启动命令、API 地址、NEXT_PUBLIC_API_URL 默认值、架构图（MODULE-BOUNDARIES.md
的 8000/8001 节点改为 8002 单一后端）、demo 脚本端口引用改为 8002。

- [ ] **Step 4: 残留检查**

```bash
grep -rn "8001\|:8000" --include="*.md" --include="*.ts" --include="*.py" --include="*.sh" --include="*.toml" . | grep -v __pycache__ | grep -v .venv | grep -v docs/superpowers || echo "no stale ports"
```

Expected: `no stale ports`（docs/superpowers 下 spec/plan 历史文档除外）

- [ ] **Step 5: 提交**

```bash
git add -A
git commit -m "docs(platform): orchestration 唯一后端——根 CLAUDE.md 依赖图重写 + thermasim 纯库化 + 端口改造面 7 处"
```

---

### Task 20: M4 全量验证

**Files:** 无（验证 + 浏览器 smoke）

- [ ] **Step 1: 静态检查全绿**

```bash
cd /home/ZWZ/ZWZ/CP-202611
uv run ruff check thermanexus/ thermasim/ contracts/ composer/ orchestration/
uv run mypy --strict thermanexus/ thermasim/ contracts/ composer/ orchestration/
cd frontend && npx tsc --noEmit
```

Expected: 三者全绿（若 mypy exclude `^tests/` 未涵盖 orchestration/tests——按 R2 修正
`exclude` 为 `^tests/|^orchestration/tests/`）

- [ ] **Step 2: 全量测试**

```bash
uv run pytest -q
```

Expected: 全绿、cov ≥ 80%（含 orchestration）

- [ ] **Step 3: 浏览器端到端 smoke**

```bash
scripts/start_dev.sh all &
# 等待就绪后：浏览器打开 http://localhost:3000
# ① 场景列表加载（GET /scenario 经代理）
# ② 打开任一场景 → 优化（POST /optimize）→ 结果图表渲染
# ③ MPC 页 → 运行闭环（POST /mpc/run）→ 轨迹渲染
# ④ 仿真 tab → /simulate/init + /simulate/step 交互
# ⑤ 一键规划（若有入口）→ /pipeline/run 轮询完成
```

- [ ] **Step 4: 终态确认**

```bash
ls thermanexus/ thermasim/ orchestration/  # api/ 目录均不存在
grep -rn "8001" frontend/ scripts/ *.md docs/*.md docs/**/*.md 2>/dev/null | grep -v docs/superpowers || echo clean
```

- [ ] **Step 5: 提交（若有残留改动）+ 合并回 main**

```bash
git add -A
git commit -m "chore: M4 全量验证收尾" || echo "无残留改动"
git checkout main && git pull --rebase 2>/dev/null; git merge feat/orchestration-top-level
```

**M4 完成** —— 里程碑验证：ruff/mypy/tsc/pytest 全绿、浏览器端到端 smoke 通过、
frontend 只连 :8002、终态无 8000/8001 残留。

---

## 计划自审记录

- **Spec 覆盖**：形态（T8 唯一 app）/ 全量搬迁（T6-T11）/ Pipeline（T12-T16）/
  in-process（T3/T8/T9）/ 工具链（T17-T19）/ 无解诊断（T12）——全部 spec 条目有对应任务。
- **已识别的执行层偏离**：web 依赖保留根 dependencies（实施注意第 1 条，理由已述）。
- **遗留待 T13 后补齐**：stage_operation / stage_closed_loop / sensitivity / pareto
  的实现以「对齐现有路由流程」为指引，T16 完成——计划不虚构未读代码。
