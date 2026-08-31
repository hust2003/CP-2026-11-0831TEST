# 气象预报输入抽象（WeatherForecastProvider）实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为 MPC 闭环新增气象预报输入抽象——`WeatherForecast` 契约 + `WeatherForecastProvider` 协议 + Oracle/Biased 双实现 + 闭环注入 + TFT decoder 未来气温接入（spec: `docs/superpowers/specs/2026-08-11-weather-forecast-provider-design.md`，已审阅修订 2026-08-12）。

**Architecture:** 契约类型落 `contracts/weather.py`（纯 Pydantic，零依赖）；协议落 `orchestration/core/weather.py`（零 HTTP，仿 `SimulatorBackend`）；实现落 `orchestration/backends/weather.py`（Oracle 典型年切片 + Biased 偏差模拟 NWP，均零 HTTP）；闭环 `run_mpc_closed_loop` 增加可注入 `weather_forecaster` 参数，默认 None → Oracle（与现状逐字节等价）。TFT 侧 `temp_C` 从 unknown reals 移入 known reals（训练）+ decoder 填预报（推理），ONNX 接口不变。

**Tech Stack:** Pydantic v2（契约）、asyncio + Protocol（orchestration）、pytorch-forecasting + ONNX Runtime（TFT）、pytest（测试）。

**前提状态（已提交 c22e1d9）：** NN 模式 hour-0 错位 bug 已修复（weather[0]/solar[0]）。

---

## 文件结构

| 文件 | 动作 | 职责 |
|---|---|---|
| `contracts/weather.py` | 新建 | `WeatherForecast` Pydantic 类型（未来 N 小时气温 + 来源标注） |
| `contracts/__init__.py` | 修改 | 顶层 import + `__all__` 导出 `WeatherForecast`（boundary.py 同款模式） |
| `tests/test_weather_forecast.py` | 新建 | 契约测试（根 tests/，避免与既有 `test_weather.py` 重名） |
| `orchestration/core/weather.py` | 新建 | `WeatherForecastProvider` 协议（@runtime_checkable，零 HTTP） |
| `orchestration/backends/weather.py` | 新建 | `OracleForecastProvider` + `BiasedForecastProvider`（零 HTTP） |
| `orchestration/backends/__init__.py` | 修改 | 导出两个 provider（ThermasimBackend 同款） |
| `orchestration/tests/test_weather_providers.py` | 新建 | provider 行为测试 |
| `orchestration/core/assemble.py` | 修改 | `ClosedLoopInputs` 加 `weather`（全季）+ `window_start` 字段 |
| `orchestration/core/closed_loop.py` | 修改 | `weather_forecaster` 参数 + NN 模式 weather 来源替换 + 过时 TODO 注释同步 |
| `orchestration/core/planning.py` | 修改 | `run_mpc_closed_loop_pipeline` 透传参数 |
| `orchestration/tests/test_closed_loop.py` | 修改 | FakeProvider 注入测试 + oracle 默认路径测试 |
| `thermanexus/control/forecast.py` | 修改 | `_build_tft_dataset` known reals 调整 + `predict(future_temp=)` + dummy onnx 接口修正 |
| `tests/test_forecast.py` | 修改 | future_temp decoder 特征断言（feed 捕获，不依赖真实模型） |
| `contracts/CLAUDE.md` | 修改 | 模块表加 `weather.py` |
| `orchestration/CLAUDE.md` | 修改 | 模块表 + provider 注入约定 + backends 职责描述 |
| 根 `CLAUDE.md` | 修改 | control 段一句（TFT 未来气温输入） |
| `pyproject.toml`、`frontend/package.json` | 修改 | 版本 0.1.43 → 0.1.44 |

**关键口径（plan 全程遵循）：**
- Oracle fetch 的 `t` 语义 = **绝对季节小时索引**（spec §4.1）；闭环传 `t_abs = inputs.window_start + 步索引`（assemble 已确认：`model_inputs[i] = slice_time(window_start + i, window_start + i + horizon)`，故 `weather.T_out[t_abs : t_abs+horizon]` 与旧 `model_inputs[t].T_ambient[:horizon]` 同源同值）。
- `closed_loop` 中 `weather_forecaster=None` 时：`inputs.weather` 存在 → 内部构造 `OracleForecastProvider(inputs.weather)`；`inputs.weather=None`（测试 stand-in）→ **旧路径** `model_inputs[t].T_ambient[:horizon]`（逐字节等价，现有测试零改动）。
- TFT decoder 特征索引（dummy 无 metadata 回退插入顺序）：`load_MW=0, temp_C=1, hour_sin=2, hour_cos=3, weekday=4, holiday=5, encoder_length=6`——temp_C 恒为索引 1。

---

### Task 1: `contracts/weather.py` — WeatherForecast 契约类型

**Files:**
- Create: `contracts/weather.py`
- Modify: `contracts/__init__.py`
- Test: `tests/test_weather_forecast.py`

- [ ] **Step 1: 写失败测试** `tests/test_weather_forecast.py`

```python
"""contracts.weather — WeatherForecast 契约类型测试。"""

from contracts import WeatherForecast


def test_weather_forecast_camelcase_serialization():
    """T_ambient → TAmbient 显式 alias（boundary.py 同款先例）。"""
    fc = WeatherForecast(horizon_start=100, TAmbient=[-5.0, 0.0, 5.0])
    assert fc.T_ambient == [-5.0, 0.0, 5.0]
    payload = fc.model_dump(by_alias=True)
    assert payload["TAmbient"] == [-5.0, 0.0, 5.0]
    assert "T_ambient" not in payload


def test_weather_forecast_defaults():
    """source 默认 oracle；GHI/wind_speed 默认空列表。"""
    fc = WeatherForecast(horizon_start=0, TAmbient=[1.0])
    assert fc.source == "oracle"
    assert fc.GHI == []
    assert fc.wind_speed == []


def test_weather_forecast_roundtrip():
    """populate_by_name：T_ambient 与 TAmbient 均可构造。"""
    from pydantic import ValidationError

    import pytest

    fc = WeatherForecast(horizon_start=0, T_ambient=[1.0, 2.0], source="nwp")
    assert fc.source == "nwp"
    with pytest.raises(ValidationError):
        WeatherForecast(horizon_start=0, TAmbient=[1.0], source="invalid")
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest tests/test_weather_forecast.py -v --no-cov`
Expected: `ModuleNotFoundError: No module named 'contracts.weather'`（import 失败）

- [ ] **Step 3: 最小实现** `contracts/weather.py`

```python
"""气象预报数据格式（NWP / oracle 未来窗口）。

与 ``contracts.boundary.WeatherProfile``（已知全量气象）区分：本类型是
未来窗口预报形态，供 MPC/TFT 消费（spec 2026-08-11）。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class WeatherForecast(BaseModel):
    """Future hourly weather forecast (NWP or oracle) consumed by MPC/TFT.

    ``horizon_start`` is the season-relative hour index (absolute clock,
    aligned with ModelInput timeline); ``T_ambient`` is the forecast for
    hours [horizon_start, horizon_start + len(T_ambient)).
    """

    horizon_start: int = Field(description="Season hour index of forecast start [h]")
    # 显式 alias：to_camel 会把 T_ambient → tAmbient（首字母缩写被小写化），
    # 与前端类型 TAmbient 不一致——必须显式覆盖（boundary.py 同款先例）。
    T_ambient: list[float] = Field(
        alias="TAmbient", description="Hourly outdoor dry-bulb temperature forecast [°C]"
    )
    GHI: list[float] = Field(default_factory=list, description="Forecast GHI [W/m²], optional")
    wind_speed: list[float] = Field(
        default_factory=list, description="Forecast wind speed [m/s], optional"
    )
    source: Literal["nwp", "oracle", "synthetic"] = "oracle"

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
```

- [ ] **Step 4: `contracts/__init__.py` 导出（两处）**

在 `from contracts.boundary import (...)` 块后追加一行 import：

```python
from contracts.weather import WeatherForecast
```

在 `__all__` 中 `"WeatherProfile"` 附近追加 `"WeatherForecast"`（文件末尾的 `__all__` 列表，按字母序插入 `"WeatherForecast",` 在 `"WeatherProfile"` 之前）。

- [ ] **Step 5: 跑测试确认通过**

Run: `uv run pytest tests/test_weather_forecast.py -v --no-cov`
Expected: 3 passed

- [ ] **Step 6: lint + 提交**

Run: `uv run ruff check contracts/weather.py contracts/__init__.py tests/test_weather_forecast.py && uv run mypy --strict contracts/weather.py`
Expected: 全绿

```bash
git add contracts/weather.py contracts/__init__.py tests/test_weather_forecast.py
git commit -m "feat(contracts): WeatherForecast 契约类型（NWP/oracle 未来窗口，TAmbient alias）"
```

---

### Task 2: `orchestration/core/weather.py` — WeatherForecastProvider 协议

**Files:**
- Create: `orchestration/core/weather.py`

（协议无可实例化的行为测试——Task 3 的 provider 用 `@runtime_checkable` isinstance 断言协议符合性。）

- [ ] **Step 1: 写协议** `orchestration/core/weather.py`

```python
"""气象预报源协议——闭环注入点（零 HTTP，仿 closed_loop.SimulatorBackend）。

orchestration/core 零 HTTP 硬约束：协议只是签名；httpx 实现放 api/ 层
（P2 延后，见 spec §4.3）。
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from contracts import WeatherForecast


@runtime_checkable
class WeatherForecastProvider(Protocol):
    """未来气象预报源——闭环注入点，零 HTTP。

    ``t`` 为季节小时索引（绝对时钟，预报起点，对齐 ModelInput 时间线）；
    ``horizon`` 为预报小时数（闭环传窗口长度）。
    """

    async def fetch(
        self, *, city: str, scenario_id: str, t: int, horizon: int
    ) -> WeatherForecast: ...
```

- [ ] **Step 2: ruff 检查**

Run: `uv run ruff check orchestration/core/weather.py && uv run mypy --strict orchestration/core/weather.py`
Expected: 全绿

- [ ] **Step 3: 提交**

```bash
git add orchestration/core/weather.py
git commit -m "feat(orchestration): WeatherForecastProvider 协议（core 零 HTTP，注入点）"
```

---

### Task 3: `orchestration/backends/weather.py` — Oracle + Biased 双实现

**Files:**
- Create: `orchestration/backends/weather.py`
- Modify: `orchestration/backends/__init__.py`
- Test: `orchestration/tests/test_weather_providers.py`

- [ ] **Step 1: 写失败测试** `orchestration/tests/test_weather_providers.py`

```python
"""orchestration.backends.weather — 气象预报 provider 测试（零 HTTP）。"""

import numpy as np
import pytest

from contracts import WeatherForecast
from orchestration.backends.weather import BiasedForecastProvider, OracleForecastProvider
from orchestration.core.weather import WeatherForecastProvider


class _Weather:
    """WeatherData 最小 stand-in（provider 只消费 T_out）。"""

    def __init__(self, t_out: list[float]) -> None:
        self.T_out = list(t_out)


@pytest.mark.asyncio
class TestOracleForecastProvider:
    async def test_slices_future_horizon(self):
        """fetch(t, horizon) 返回 T_out[t:t+horizon]，source=oracle。"""
        weather = _Weather([float(i) for i in range(100)])
        provider = OracleForecastProvider(weather)
        fc = await provider.fetch(city="xian", scenario_id="xian-001", t=10, horizon=48)
        assert isinstance(fc, WeatherForecast)
        assert fc.horizon_start == 10
        assert fc.T_ambient == list(range(10, 58))
        assert fc.source == "oracle"

    async def test_matches_model_input_slice(self):
        """与闭环旧路径同源同值：model_inputs[t].T_ambient[:horizon]。"""
        weather = _Weather([float(i) for i in range(100)])
        provider = OracleForecastProvider(weather)
        fc = await provider.fetch(city="xian", scenario_id="xian-001", t=37, horizon=48)
        assert fc.T_ambient == [float(i) for i in range(37, 85)]

    async def test_raises_on_overflow(self):
        """t + horizon > len(T_out) → ValueError（装配封顶，越界 = bug）。"""
        provider = OracleForecastProvider(_Weather([float(i) for i in range(50)]))
        with pytest.raises(ValueError, match="out of range"):
            await provider.fetch(city="xian", scenario_id="xian-001", t=10, horizon=48)


@pytest.mark.asyncio
class TestBiasedForecastProvider:
    async def test_adds_gaussian_bias_and_marks_nwp(self):
        """偏差均值≈0、std≈bias_std_C、source=nwp。"""
        weather = _Weather([20.0] * 2000)
        provider = BiasedForecastProvider(
            OracleForecastProvider(weather), bias_std_C=2.0, seed=7
        )
        fc = await provider.fetch(city="xian", scenario_id="xian-001", t=0, horizon=500)
        assert fc.source == "nwp"
        assert abs(np.mean(fc.T_ambient) - 20.0) < 0.3
        assert abs(np.std(fc.T_ambient) - 2.0) < 0.3

    async def test_deterministic_with_seed(self):
        """同 seed → 同偏差序列（测试/演示可复现）。"""
        weather = _Weather([20.0] * 100)
        p1 = BiasedForecastProvider(OracleForecastProvider(weather), bias_std_C=1.0, seed=42)
        p2 = BiasedForecastProvider(OracleForecastProvider(weather), bias_std_C=1.0, seed=42)
        fc1 = await p1.fetch(city="c", scenario_id="s", t=0, horizon=48)
        fc2 = await p2.fetch(city="c", scenario_id="s", t=0, horizon=48)
        assert fc1.T_ambient == fc2.T_ambient

    async def test_conforms_to_protocol(self):
        """双实现符合 WeatherForecastProvider 协议（runtime_checkable）。"""
        oracle = OracleForecastProvider(_Weather([0.0] * 48))
        biased = BiasedForecastProvider(oracle)
        assert isinstance(oracle, WeatherForecastProvider)
        assert isinstance(biased, WeatherForecastProvider)
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest orchestration/tests/test_weather_providers.py -v --no-cov`
Expected: `ModuleNotFoundError: No module named 'orchestration.backends.weather'`

- [ ] **Step 3: 最小实现** `orchestration/backends/weather.py`

```python
"""气象预报 provider 实现——Oracle（典型年切片）+ Biased（模拟 NWP 偏差）。

零 HTTP：真实 NWP httpx 客户端 P2 延后（api/ 层，spec §4.3）。
"""

from __future__ import annotations

from typing import Any

import numpy as np

from contracts import WeatherForecast


class OracleForecastProvider:
    """从全季已知天气按绝对季节小时索引切片未来 horizon 小时（完美预见）。

    构造参数 ``weather`` 为全季天气对象（消费 ``T_out`` 属性；闭环传
    ``ClosedLoopInputs.weather``——与 ModelInput 同源）。
    """

    def __init__(self, weather: Any) -> None:
        self._t_out = list(weather.T_out)

    async def fetch(
        self, *, city: str, scenario_id: str, t: int, horizon: int
    ) -> WeatherForecast:
        if t + horizon > len(self._t_out):
            raise ValueError(
                f"weather forecast out of range: t={t} + horizon={horizon} > "
                f"len(T_out)={len(self._t_out)}"
            )
        return WeatherForecast(
            horizon_start=t,
            T_ambient=self._t_out[t : t + horizon],
            source="oracle",
        )


class BiasedForecastProvider:
    """模拟 NWP：Oracle 基础上叠加高斯偏差（演示/测试用，零 HTTP）。

    ``bias_std_C`` 为偏差幅度（默认 1.0），``seed`` 固定时输出可复现。
    """

    def __init__(
        self,
        oracle: OracleForecastProvider,
        *,
        bias_std_C: float = 1.0,
        seed: int | None = None,
    ) -> None:
        self._oracle = oracle
        self._bias_std_C = bias_std_C
        self._rng = np.random.default_rng(seed)

    async def fetch(
        self, *, city: str, scenario_id: str, t: int, horizon: int
    ) -> WeatherForecast:
        oracle_fc = await self._oracle.fetch(
            city=city, scenario_id=scenario_id, t=t, horizon=horizon
        )
        biased = [
            float(v + self._rng.normal(0.0, self._bias_std_C))
            for v in oracle_fc.T_ambient
        ]
        return WeatherForecast(
            horizon_start=t,
            T_ambient=biased,
            source="nwp",
        )
```

- [ ] **Step 4: `orchestration/backends/__init__.py` 导出**

```python
"""orchestration.backends — 后端实现（仿真引擎 / 气象预报源）。"""

from orchestration.backends.thermasim import ThermasimBackend
from orchestration.backends.weather import BiasedForecastProvider, OracleForecastProvider

__all__ = ["ThermasimBackend", "OracleForecastProvider", "BiasedForecastProvider"]
```

- [ ] **Step 5: 跑测试确认通过**

Run: `uv run pytest orchestration/tests/test_weather_providers.py -v --no-cov`
Expected: 6 passed（注意：如报 `pytest.mark.asyncio` 未注册，用 `pytest.mark.asyncio` 已由 anyio 插件支持——项目已装 `anyio` pytest 插件，test_closed_loop 的 async 测试先例可用）

- [ ] **Step 6: lint + 提交**

Run: `uv run ruff check orchestration/backends/weather.py orchestration/backends/__init__.py orchestration/tests/test_weather_providers.py && uv run mypy --strict orchestration/backends/weather.py`
Expected: 全绿

```bash
git add orchestration/backends/weather.py orchestration/backends/__init__.py orchestration/tests/test_weather_providers.py
git commit -m "feat(orchestration): Oracle/Biased 气象预报 provider（典型年切片 + 模拟 NWP 偏差）"
```

---

### Task 4: 闭环接入 — ClosedLoopInputs 字段 + weather_forecaster 注入

**Files:**
- Modify: `orchestration/core/assemble.py`（ClosedLoopInputs 加 `weather`/`window_start` 字段 + 构造处填值）
- Modify: `orchestration/core/closed_loop.py`（参数 + weather 来源 + TODO 注释同步）
- Modify: `orchestration/core/planning.py`（透传）
- Test: `orchestration/tests/test_closed_loop.py`（扩展）

- [ ] **Step 1: 写失败测试**（追加到 `orchestration/tests/test_closed_loop.py` 末尾）

```python
class _FakeProvider:
    """注入用气象预报 fake：返回固定 T_ambient 序列。"""

    def __init__(self, temps: list[float]) -> None:
        self._temps = temps

    async def fetch(self, *, city: str, scenario_id: str, t: int, horizon: int):
        from contracts import WeatherForecast

        return WeatherForecast(horizon_start=t, TAmbient=self._temps[:horizon])


def _controller_with_weather_capture(dispatch_mw=1000.0):
    """同 _controller，但记录每步收到的 weather 参数。"""

    class _Controller:
        def __init__(self) -> None:
            self.weathers: list[list[float] | None] = []

        def step(self, state, t, model_input=None, weather=None):
            self.weathers.append(weather)
            return MPCStepResult(
                dispatch={"coal_chp": {"0": dispatch_mw, "1": 0.0}},
                T_indoor_pred=[999.0, 999.0],
                soc_pred=[0.0],
                status="optimal",
            )

    return _Controller()


@pytest.mark.asyncio
async def test_closed_loop_uses_injected_weather_forecaster():
    """注入 FakeProvider 时 NN 模式 weather = provider 返回值（async await 先行）。"""
    from orchestration.core.closed_loop import run_mpc_closed_loop

    backend = FakeBackend(
        Observation(timestep=0, zone_indoor_temps={"0": 20.0, "1": 19.0}, storage_soc={})
    )
    controller = _controller_with_weather_capture()
    provider = _FakeProvider([-3.5, -2.5, -1.5] * 48)
    inputs = _inputs(n_capped=2)
    await run_mpc_closed_loop(
        controller,
        backend,
        city="xian",
        scenario_id="xian-001",
        initial_state=MPCState(T_indoor=[20.0, 19.0], soc=[], T_out_recent=[2.0] * 72),
        inputs=inputs,
        weather_forecaster=provider,
    )
    assert controller.weathers == [[-3.5, -2.5, -1.5] * 48] * 2


@pytest.mark.asyncio
async def test_closed_loop_default_oracle_when_weather_present():
    """weather_forecaster=None 且 inputs.weather 存在 → Oracle 切片（同源同值）。"""
    from orchestration.core.closed_loop import run_mpc_closed_loop

    backend = FakeBackend(
        Observation(timestep=0, zone_indoor_temps={"0": 20.0, "1": 19.0}, storage_soc={})
    )
    controller = _controller_with_weather_capture()
    inputs = _inputs(n_capped=2)
    inputs.weather = SimpleNamespace(T_out=[float(i) for i in range(200)])
    inputs.window_start = 5
    await run_mpc_closed_loop(
        controller,
        backend,
        city="xian",
        scenario_id="xian-001",
        initial_state=MPCState(T_indoor=[20.0, 19.0], soc=[], T_out_recent=[2.0] * 72),
        inputs=inputs,
    )
    # 步 t 传绝对小时 = window_start + t：weather = T_out[5:5+48]、T_out[6:6+48]
    assert controller.weathers[0] == [float(i) for i in range(5, 5 + 48)]
    assert controller.weathers[1] == [float(i) for i in range(6, 6 + 48)]
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest orchestration/tests/test_closed_loop.py::test_closed_loop_uses_injected_weather_forecaster orchestration/tests/test_closed_loop.py::test_closed_loop_default_oracle_when_weather_present -v --no-cov`
Expected: `TypeError: run_mpc_closed_loop() got an unexpected keyword argument 'weather_forecaster'`

- [ ] **Step 3: 最小实现**

**3a. `orchestration/core/assemble.py` ClosedLoopInputs 加字段**（dataclass 末尾，带默认值兼容测试）：

```python
    t_out_recent: list[float]                # TFT 过去窗口（全季前 72h，独立于切片）
    weather: Any | None = None               # 全季天气（oracle 预报源；测试 stand-in 缺省 None）
    window_start: int = 0                    # 窗口起点（绝对季节小时索引，oracle fetch 用）
```

**3b. `assemble_closed_loop_inputs` 构造处填值**（`return ClosedLoopInputs(...)` 内，`t_out_recent` 之后）：

```python
        weather=weather,
        window_start=window_start,
```

**3c. `orchestration/core/closed_loop.py`**：

- 模块 import 区追加（ThermasimBackend 不 import——core 零 backends 依赖，Oracle 直接用）：

```python
from orchestration.core.weather import WeatherForecastProvider
from orchestration.backends.weather import OracleForecastProvider
```

（注意：`orchestration/backends` import `orchestration.core.weather`？backends 现在 import core 的协议——检查依赖方向：backends → core 的 Protocol + contracts，无循环。closed_loop（core）→ backends.weather 实现——core 依赖 backends 与"core 零 api 依赖"规则不冲突（backends 非 api）。现有 closed_loop 已 import contracts/assemble。OK。）

- 签名：

```python
async def run_mpc_closed_loop(
    controller: Any,  # step 接口 duck-typed（MPCController 或测试 fake）
    backend: SimulatorBackend,
    *,
    city: str,
    scenario_id: str,
    initial_state: MPCState,
    inputs: ClosedLoopInputs,  # orchestration.assemble（同包，无循环 import）
    weather_forecaster: WeatherForecastProvider | None = None,
) -> ClosedLoopResult:
```

- docstring Parameters 追加：

```
    weather_forecaster : WeatherForecastProvider or None
        气象预报源（NN 模式 weather 参数来源）。None 时：inputs.weather 存在 →
        内部 OracleForecastProvider（同源同值）；否则回退旧路径
        model_inputs[t].T_ambient[:horizon]（测试 stand-in 兼容，逐字节等价）。
```

- 循环内 weather 传参处替换（现 closed_loop.py:124 `weather=list(inputs.model_inputs[t].T_ambient[:horizon]),`）：

```python
        # 气象预报来源：注入 provider → await fetch（绝对小时 = 窗口起点 + 步）；
        # 默认 None → inputs.weather 存在时 Oracle 切片（同源同值），否则旧路径
        # model_inputs[t].T_ambient[:horizon]（测试 stand-in，逐字节等价）。
        if weather_forecaster is None and inputs.weather is not None:
            weather_forecaster = OracleForecastProvider(inputs.weather)
        if weather_forecaster is not None:
            wf = await weather_forecaster.fetch(
                city=city, scenario_id=scenario_id,
                t=inputs.window_start + t, horizon=horizon,
            )
            weather_arg = list(wf.T_ambient)
        else:
            weather_arg = list(inputs.model_inputs[t].T_ambient[:horizon])
        result = await asyncio.to_thread(
            controller.step,
            current,
            t,
            model_input=inputs.model_inputs[t],
            weather=weather_arg,
        )
```

（即把原 `asyncio.to_thread(...)` 调用改为先解析 weather_arg 再调用；`city`/`scenario_id` 已是函数参数 ✓。）

- **过时 TODO 注释同步**（closed_loop.py:118-123 现注释块，替换为）：

```python
        # （2026-08-12：weather 来源已 provider 化，hour-0 口径修复见
        # c22e1d9——此处仅传参，_step_nn 内部取 weather[0]）
```

**3d. `orchestration/core/planning.py`**：

- 签名追加（`backend: SimulatorBackend | None = None` 之后）：

```python
    weather_forecaster: WeatherForecastProvider | None = None,
```

- import 区追加（函数内 import 块）：

```python
    from orchestration.core.weather import WeatherForecastProvider
```

- 调 `run_mpc_closed_loop` 处追加传参：

```python
        weather_forecaster=weather_forecaster,
```

- docstring Parameters 追加：

```
    weather_forecaster : WeatherForecastProvider or None
        气象预报源（NN 模式 weather 来源；None → 默认 Oracle，与现状等价）。
```

- [ ] **Step 4: 跑测试确认通过**

Run: `uv run pytest orchestration/tests/test_closed_loop.py -v --no-cov`
Expected: 原有测试 + 2 新测试全绿（原测试走 `inputs.weather=None` 旧路径，零改动回归）

- [ ] **Step 5: lint + 提交**

Run: `uv run ruff check orchestration/core/assemble.py orchestration/core/closed_loop.py orchestration/core/planning.py orchestration/tests/test_closed_loop.py && uv run mypy --strict orchestration/core/assemble.py orchestration/core/closed_loop.py orchestration/core/planning.py`
Expected: 全绿

```bash
git add orchestration/core/assemble.py orchestration/core/closed_loop.py orchestration/core/planning.py orchestration/tests/test_closed_loop.py
git commit -m "feat(orchestration): 闭环气象预报注入——weather_forecaster 参数 + Oracle 默认（同源同值）"
```

---

### Task 5: TFT 未来气温接入 — known reals + predict(future_temp=) + dummy 接口修正

**Files:**
- Modify: `thermanexus/control/forecast.py`
- Modify: `tests/test_forecast.py`
- Test: `tests/test_forecast.py`（扩展）

- [ ] **Step 1: 写失败测试**（追加到 `tests/test_forecast.py`）

```python
class TestLoadForecasterTFTPredict:
    """predict(future_temp=) — decoder temp_C 填预报值（feed 捕获，不依赖真实模型）。"""

    @pytest.fixture
    def dummy_onnx(self, tmp_path):
        from thermanexus.control.forecast import _make_dummy_forecast_onnx

        path = tmp_path / "dummy_fc.onnx"
        _make_dummy_forecast_onnx(str(path))
        return str(path)

    def _capture_feed(self, forecaster, monkeypatch, out_shape=(1, 48, 3)):
        captured: dict = {}

        def fake_run(output_names, feed):
            captured["feed"] = feed
            return [np.full(out_shape, 50.0, dtype=np.float32)]

        monkeypatch.setattr(forecaster._session, "run", fake_run)
        return captured

    def test_predict_fills_decoder_temp_with_future_temp(
        self, dummy_onnx, monkeypatch, sample_input
    ):
        """future_temp 提供 → decoder_cont[:, :, 1]（temp_C 索引）== future_temp。"""
        from thermanexus.control.forecast import LoadForecasterTFT

        forecaster = LoadForecasterTFT(dummy_onnx)
        captured = self._capture_feed(forecaster, monkeypatch)
        past_load, past_temp, features = sample_input
        future_temp = np.arange(48, dtype=np.float32)

        forecaster.predict(
            past_load, past_temp, features, future_temp=future_temp
        )

        decoder = captured["feed"]["decoder_cont"]
        assert decoder.shape == (1, 48, 7)  # [batch, horizon, 7 features]
        assert np.allclose(decoder[0, :, 1], future_temp)  # 索引 1 = temp_C

    def test_predict_decoder_temp_zero_when_no_future_temp(
        self, dummy_onnx, monkeypatch, sample_input
    ):
        """future_temp=None → decoder temp_C 全零（旧行为向后兼容）。"""
        from thermanexus.control.forecast import LoadForecasterTFT

        forecaster = LoadForecasterTFT(dummy_onnx)
        captured = self._capture_feed(forecaster, monkeypatch)
        past_load, past_temp, features = sample_input

        forecaster.predict(past_load, past_temp, features)

        decoder = captured["feed"]["decoder_cont"]
        assert np.allclose(decoder[0, :, 1], 0.0)

    def test_dataset_treats_temp_as_known_reals(self):
        """训练数据集：temp_C 在 time_varying_known_reals（decoder 训练见真值）。"""
        from thermanexus.control.forecast import _build_tft_dataset

        import pandas as pd

        df = pd.DataFrame(
            {
                "time_idx": list(range(100)),
                "load_MW": [50.0] * 100,
                "temp_C": [2.0] * 100,
                "hour_sin": [0.0] * 100,
                "hour_cos": [1.0] * 100,
                "weekday": [0] * 100,
                "holiday": [0] * 100,
                "group_id": ["zone_0"] * 100,
            }
        )
        cfg = {
            "past_window": 72,
            "forecast_horizon": 48,
        }
        ds = _build_tft_dataset(df, cfg)
        assert "temp_C" in ds.time_varying_known_reals
        assert "temp_C" not in ds.time_varying_unknown_reals
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest tests/test_forecast.py -v --no-cov -k "TestLoadForecasterTFTPredict"`
Expected: 
- `test_predict_fills_decoder_temp_with_future_temp` → `TypeError: predict() got an unexpected keyword argument 'future_temp'`
- `test_predict_decoder_temp_zero_when_no_future_temp` → dummy 模型输入名不匹配（`feed` 无 `decoder_cont` 键 → KeyError）
- `test_dataset_treats_temp_as_known_reals` → `"temp_C" in known` 断言失败

- [ ] **Step 3: 最小实现** `thermanexus/control/forecast.py`

**3a. `_make_dummy_forecast_onnx` 接口修正**（与 `LoadForecasterTFT` 实际接口一致：encoder_cont/decoder_cont 双输入 + 7 特征）：

```python
def _make_dummy_forecast_onnx(output_path: str, seq_len: int = 72, pred_len: int = 48) -> None:
    """Generate a synthetic TFT ONNX model for inference-path testing.

    Creates a minimal ONNX graph that:
    - Takes encoder_cont [1, 72, 7] + decoder_cont [1, 48, 7]
      (7 features: load_MW, temp_C, hour_sin, hour_cos, weekday, holiday, encoder_length)
    - Outputs [1, 48, 3] (P10, P50, P90 quantile forecasts)
    - All outputs are constant 50 MW (sufficient for testing the inference path)
    """
    import onnx
    from onnx import TensorProto, helper

    encoder_info = helper.make_tensor_value_info("encoder_cont", TensorProto.FLOAT, [1, seq_len, 7])
    decoder_info = helper.make_tensor_value_info("decoder_cont", TensorProto.FLOAT, [1, pred_len, 7])

    const_output = helper.make_tensor(
        name="const_out",
        data_type=TensorProto.FLOAT,
        dims=[1, pred_len, 3],
        vals=[50.0] * (pred_len * 3),
    )

    const_node = helper.make_node(
        "Constant",
        inputs=[],
        outputs=["output"],
        value=const_output,
    )

    graph = helper.make_graph(
        nodes=[const_node],
        name="synthetic_tft",
        inputs=[encoder_info, decoder_info],
        outputs=[helper.make_tensor_value_info("output", TensorProto.FLOAT, [1, pred_len, 3])],
        initializer=[],
    )

    opset_id = helper.make_opsetid("", 21)
    model = helper.make_model(
        graph, producer_name="thermanexus-synthetic", opset_imports=[opset_id]
    )
    onnx.save(model, output_path)
```

**3b. `_build_tft_dataset` 调整 known/unknown reals**（forecast.py:369-370）：

```python
        # temp_C 移入 known reals（2026-08-12，spec §6.1）：气象预报精度足够高，
        # decoder 训练即见未来气温真值；推理时填 NWP 预报值而非零。
        time_varying_known_reals=["hour_sin", "hour_cos", "weekday", "holiday", "temp_C"],
        time_varying_unknown_reals=["load_MW"],
```

**3c. `predict` 签名 + decoder 填值**：

```python
    def predict(
        self,
        past_load: np.ndarray,
        past_temp: np.ndarray,
        features: dict[str, np.ndarray],
        future_temp: np.ndarray | None = None,
    ) -> QuantileForecast:
```

docstring Parameters 追加：

```
        future_temp : np.ndarray or None
            Future horizon-hour outdoor temperature forecast [deg C],
            shape (forecast_horizon,).  ``None`` fills zeros (legacy
            behavior — decoder treats unknown values as zero).
```

decoder_feats 组装处（forecast.py:218-226）替换：

```python
        # Decoder: 未来 forecast_horizon 时间特征；load 为未知量填零，temp 填
        # 未来气温预报（2026-08-12 起，spec §6.2——训练侧 temp_C 已为 known
        # reals）；future_temp=None 时填零（旧行为向后兼容）。
        decoder_feats = {
            "load_MW": np.zeros(forecast_horizon, dtype=np.float32),
            "temp_C": (
                future_temp.astype(np.float32)
                if future_temp is not None
                else np.zeros(forecast_horizon, dtype=np.float32)
            ),
            "hour_sin": future_hour_sin,
            "hour_cos": future_hour_cos,
            "weekday": future_weekday.astype(np.float32),
            "holiday": future_holiday,
            "encoder_length": np.full(forecast_horizon, enc_len_value, dtype=np.float32),
        }
```

- [ ] **Step 4: 跑测试确认通过**

Run: `uv run pytest tests/test_forecast.py -v --no-cov`
Expected: 原有测试（skips 除外）+ 3 新测试全绿（`test_predict_output_length` 在无真实 ONNX 时 skip 保持）

- [ ] **Step 5: lint + 提交**

Run: `uv run ruff check thermanexus/control/forecast.py tests/test_forecast.py && uv run mypy --strict thermanexus/control/forecast.py`
Expected: 全绿

```bash
git add thermanexus/control/forecast.py tests/test_forecast.py
git commit -m "feat(control): TFT decoder 未来气温输入——temp_C 移入 known reals + predict(future_temp=)"
```

---

### Task 6: 重训 ONNX + 文档同步 + 版本 bump

**Files:**
- Modify: `models/load_forecast.onnx`（重训产物，gitignored）
- Modify: `contracts/CLAUDE.md`
- Modify: `orchestration/CLAUDE.md`
- Modify: 根 `CLAUDE.md`
- Modify: `pyproject.toml`、`frontend/package.json`

- [ ] **Step 1: 链路验证重训（epochs=1，直跑——小验证允许）**

Run: `uv run python -c "from thermanexus.control.forecast import train_tft; train_tft(None, None, 'models/load_forecast.onnx', epochs=1)"`
Expected: 完成并导出 `models/load_forecast.onnx`（fp32 ~14MB，gitignored）

- [ ] **Step 2: 全量重训（SLURM 纪律）**

全量（epochs 取 `data/config/training.yaml` 的 `tft.max_epochs`）走 SLURM——scripts/ 现有训练 sbatch 优先复用，否则新增 `scripts/sbatch_train_tft.sbatch`（参照既有 sbatch 模板：`#!/bin/bash` + `#SBATCH` 头 + `uv run python -c "..."`）。提交后 `squeue` 确认。**注意**：训练完成前 Task 6 不标记完成，模型替换由训练产出。

（若用户决定全量重训延后——合成数据阶段模型质量非评审点——则以 Step 1 的 epochs=1 产物为准并记录注记。）

- [ ] **Step 3: 文档同步**

**3a. `contracts/CLAUDE.md` 模块表** 追加一行：

```markdown
| `weather.py` | 气象预报契约——WeatherForecast（未来窗口 + source 标注，TAmbient alias；与 boundary.WeatherProfile 已知全量形态区分） | ~40 |
```

**3b. `orchestration/CLAUDE.md`**：

- 模块表 `core/` 区追加：

```markdown
| `core/weather.py` | 气象预报源协议（注入点） | `WeatherForecastProvider` |
```

- `backends/` 区追加：

```markdown
| `backends/weather.py` | 气象预报实现（零 HTTP） | `OracleForecastProvider`、`BiasedForecastProvider` |
```

- backends 段职责描述改：

```markdown
### backends/（SimulatorBackend 实现 / 预报源实现）
```

- 关键约定追加（closed_loop.py 协议段后）：

```markdown
- 气象预报注入：`run_mpc_closed_loop_pipeline(..., weather_forecaster=...)`——
  None → 默认 OracleForecastProvider(inputs.weather)（同源同值）；真实 NWP
  httpx 实现 P2 延后（api/ 层）
```

**3c. 根 `CLAUDE.md`** control 段一句（Key Design Decisions 的 MPC 条目末尾追加）：

```markdown
; 气象预报输入抽象（2026-08-12：WeatherForecastProvider 协议 + Oracle/Biased 实现 + TFT decoder 未来气温输入）
```

- [ ] **Step 4: 版本 bump**

`pyproject.toml:3`：`version = "0.1.43"` → `"0.1.44"`；`frontend/package.json:3`：`"version": "0.1.43"` → `"0.1.44"`。

- [ ] **Step 5: 全量回归 + 提交**

Run: `uv run pytest tests/test_mpc.py tests/test_forecast.py tests/test_weather_forecast.py orchestration/tests/test_weather_providers.py orchestration/tests/test_closed_loop.py -q --no-cov`
Expected: 全绿

```bash
git add contracts/CLAUDE.md orchestration/CLAUDE.md CLAUDE.md pyproject.toml frontend/package.json
git commit -m "chore(release): 0.1.44 + 气象预报输入抽象文档同步"
```

---

## Self-Review 记录

**Spec 覆盖**：
- spec §3（WeatherForecast 契约 + 导出）→ Task 1 ✓
- spec §4.1（协议）→ Task 2 ✓；§4.2（Oracle/Biased）→ Task 3 ✓；§4.3（真实 NWP 占位，不写码）→ 无任务，spec 已声明 P2 ✓
- spec §5（闭环接入：assemble 字段 / closed_loop 参数 / planning 透传 / api 层现状）→ Task 4 ✓
- spec §6.1（known reals）/§6.2（推理填值 + 死变量注记）/§6.3（重训 + gitignored）→ Task 5 + 6 ✓
- spec §7（测试矩阵 4 层）→ Task 1/3/4/5 对应 ✓
- spec §8（文档同步 3 处）→ Task 6 Step 3 ✓
- spec §9（bump 0.1.44 + 提交粒度）→ Task 6 Step 4 ✓

**占位符扫描**：无 TBD/TODO 占位（Task 6 Step 2 的"复用/新增 sbatch"是明确的二选一执行分支，非占位）。

**类型一致性**：
- `WeatherForecast(horizon_start, T_ambient/TAmbient, GHI, wind_speed, source)` 在 Task 1 定义，Task 3（实现）/Task 4（FakeProvider）构造方式一致（TAmbient 关键字）✓
- `WeatherForecastProvider.fetch(*, city, scenario_id, t, horizon)` 签名在 Task 2 定义，Task 3 两实现 + Task 4 FakeProvider + 闭环调用全部一致 ✓
- `OracleForecastProvider(weather)` 消费 `weather.T_out`——Task 3 测试用 `_Weather` stand-in，Task 4 闭环用 `inputs.weather`（assemble 传 WeatherData，有 `T_out` 属性）✓
- `ClosedLoopInputs.weather`/`window_start` 字段默认值（None/0）与 test_closed_loop 的 SimpleNamespace 兼容 ✓
- TFT decoder 特征索引 temp_C=1（插入顺序）——Task 5 测试与实现一致 ✓
