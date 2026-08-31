# MPC 制冷段闭环窗口接入 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让 MPC 闭环支持夏季峰值制冷周窗口（wuhan 先行），溴化锂机组被真实容量约束地调度，C7 舒适带随季节切换（op+MPC 共享工厂）。

**Architecture:** 三处核心修复 + 窗口装配：① `slice_time` 传播 `cooling_mask`（否则 `_cooling_gate` 静默 no-op）；② `_step_lp` 注入投资解容量（完成 `_mpc_capacities` 1e9 TODO）；③ `_comfort.py` 按 `cooling_mask` 逐时切换舒适带（供热 18-22°C / 制冷 26±2°C）。随后 `assemble_closed_loop_inputs` 加 `window` 参数（冷却 = 全供暖年 + `generate_annual_demand` + 峰值制冷周偏移），`run_mpc_closed_loop_pipeline` 透传 + 强制 LP。

**Tech Stack:** Python 3.14, Pyomo + HiGHS, contracts/ModelInput, thermanexus.control.mpc, orchestration.core.assemble/planning, pytest。

**Spec:** `docs/superpowers/specs/2026-08-10-mpc-cooling-window-design.md`（worktree-mpc-cooling，commit 0115d2e）

---

### Task 1: `slice_time` 传播 `cooling_mask`

**Files:**
- Modify: `contracts/model_input.py:240-302`（`slice_time` 构造器）
- Test: `tests/test_wind_capacity_factor.py`（现有 slice_time 测试之家，见 :146/:203）

- [ ] **Step 1: 写失败测试**

在 `tests/test_wind_capacity_factor.py` 追加：

```python
class TestSliceTimeCoolingMask:
    """ModelInput.slice_time 必须传播 cooling_mask（否则 _cooling_gate 静默 no-op）。"""

    def _mi_with_mask(self):
        from contracts import ModelInput
        import numpy as np

        return ModelInput(
            demand=np.zeros((48, 1)),
            T_ambient=np.zeros(48),
            solar_irradiance=np.zeros(48),
            electricity_price=np.zeros(48),
            zone_ids=["z1"],
            source_ids=["absorption_chiller"],
            storage_ids=[],
            timesteps=list(range(48)),
            cooling_mask=np.array([0.0] * 24 + [1.0] * 24),
        )

    def test_slice_propagates_mask(self):
        sub = self._mi_with_mask().slice_time(12, 36)
        assert sub.cooling_mask is not None
        assert len(sub.cooling_mask) == 24
        assert sub.cooling_mask[:12].tolist() == [0.0] * 12
        assert sub.cooling_mask[12:].tolist() == [1.0] * 12

    def test_slice_without_mask_stays_none(self):
        from contracts import ModelInput
        import numpy as np

        mi = ModelInput(
            demand=np.zeros((48, 1)),
            T_ambient=np.zeros(48),
            solar_irradiance=np.zeros(48),
            electricity_price=np.zeros(48),
            zone_ids=["z1"],
            source_ids=["gas_boiler"],
            storage_ids=[],
            timesteps=list(range(48)),
        )
        assert mi.slice_time(0, 24).cooling_mask is None
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/test_wind_capacity_factor.py -k TestSliceTimeCoolingMask -v`
Expected: FAIL（`sub.cooling_mask` 为 None——`AttributeError`/断言失败）

- [ ] **Step 3: 实现**

`contracts/model_input.py` 的 `slice_time` 构造器参数表追加一行（放在 `wind_capacity_factor=` 之前）：

```python
            cooling_mask=(
                self.cooling_mask[start:end]
                if self.cooling_mask is not None
                else None
            ),
```

- [ ] **Step 4: 运行确认通过**

Run: `uv run pytest tests/test_wind_capacity_factor.py -k TestSliceTimeCoolingMask -v`
Expected: PASS（2 passed）

- [ ] **Step 5: 回归 + 提交**

Run: `uv run pytest tests/test_wind_capacity_factor.py tests/test_mpc.py -q` → 全过
```bash
git add contracts/model_input.py tests/test_wind_capacity_factor.py
git commit -m "fix(contracts): slice_time 传播 cooling_mask——溴化锂制冷段门控在 MPC 48h 切片生效"
```

---

### Task 2: C7 季节感知舒适带（共享工厂，op+MPC 同步）

**Files:**
- Modify: `thermanexus/optimization/constraints/_comfort.py:14-61`
- Test: `tests/test_comfort_quality.py`

设计：`model_input.cooling_mask` 存在且覆盖 `model.T` 时，建 `model.comfort_cooling_mask`（逐时）、`model.comfort_cooling_lo/hi`（`cooling_setpoint_c ± (T_max-T_min)/2`）；规则逐时选带。无 mask → 零行为变化。

- [ ] **Step 1: 写失败测试**

`tests/test_comfort_quality.py` 追加：

```python
class TestComfortSeasonalBand:
    """C7 舒适带随制冷段掩码逐时切换（op LP 全季与 MPC 48h 切片共用）。"""

    @pytest.fixture
    def cooling_config(self):
        from contracts import ComfortConfig, Config, EconomicParams, FuelPrices, \
            HeatingSeason, NetworkConfig, NetworkParams, OptimizationConfig, \
            ScenarioMeta, SpatialConfig, TechnologyConfig, TechnologyOverride, \
            TemporalConfig, ZoneConfig

        return Config(
            meta=ScenarioMeta(id="cooling-test", name="Cooling Test",
                              description="", base_preset="test",
                              created="2026-08-10"),
            spatial=SpatialConfig(
                zones=[ZoneConfig(id="z1", name="Z1")],
                network=NetworkConfig(pipes=[]),
            ),
            temporal=TemporalConfig(
                heating_season=HeatingSeason(start="2025-11-15",
                                             end="2026-03-15"),
                n_typical_days=12,
            ),
            comfort=ComfortConfig(T_min=18.0, T_max=22.0),
            economic=EconomicParams(
                discount_rate=0.05,
                fuel_prices=FuelPrices(
                    coal_CNY_per_MWh=100.0, natural_gas_CNY_per_MWh=300.0,
                    biomass_CNY_per_MWh=200.0),
                electricity_price_CNY_per_MWh=500.0,
                grid_emission_factor_tCO2_per_MWh=0.6,
            ),
            network_params=NetworkParams(
                heat_loss_coefficient_W_per_mK_default=0.02,
                supply_temp_C=90.0, return_temp_C=50.0,
            ),
            technologies=TechnologyConfig(
                sources={
                    "absorption_chiller": TechnologyOverride(
                        capex_CNY_per_MW=800000.0,
                        opex_fixed_CNY_per_MW_per_year=20000.0,
                        opex_variable_CNY_per_MWh=5.0,
                        fuel_type=None, efficiency=1.0, lifetime_years=20,
                        emission_tCO2_per_MWh=0.0),
                },
                storage={},
            ),
            optimization=OptimizationConfig(
                cooling_demand=True, cooling_setpoint_c=26.0,
                absorption_cop=1.0,
            ),
        )

    @pytest.fixture
    def cooling_model_input(self):
        from contracts import ModelInput
        import numpy as np

        return ModelInput(
            demand=np.zeros((48, 1)),
            T_ambient=np.zeros(48),
            solar_irradiance=np.zeros(48),
            electricity_price=np.zeros(48),
            zone_ids=["z1"],
            source_ids=["absorption_chiller"],
            storage_ids=[],
            timesteps=list(range(48)),
            cooling_mask=np.array([0.0] * 24 + [1.0] * 24),
            building_C_MW_per_K_per_h=np.array([1.0]),
            building_UA_MW_per_K=np.array([0.5]),
            building_T_setpoint_C=np.array([20.0]),
        )

    def test_cooling_band_params_created(self, cooling_config,
                                         cooling_model_input):
        from thermanexus.optimization._base_model import _build_base_model
        from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

        model = _build_base_model(cooling_config, cooling_model_input,
                                  OPERATION_CONSTRAINTS,
                                  t_indoor_init=[20.0])
        assert model.comfort_cooling_lo.value == 24.0   # 26 - (22-18)/2
        assert model.comfort_cooling_hi.value == 28.0   # 26 + 2
        assert model.comfort_cooling_mask[24].value == 1.0
        assert model.comfort_cooling_mask[0].value == 0.0

    def test_band_switches_per_timestep(self, cooling_config,
                                        cooling_model_input):
        from pyomo.environ import value
        from thermanexus.optimization._base_model import _build_base_model
        from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

        model = _build_base_model(cooling_config, cooling_model_input,
                                  OPERATION_CONSTRAINTS,
                                  t_indoor_init=[20.0])
        # 供热步：供热带下限 18；制冷步：制冷带下限 24
        assert value(model.comfort_lower[4, "z1"].lower) == 18.0
        assert value(model.comfort_upper[4, "z1"].upper) == 22.0
        assert value(model.comfort_lower[30, "z1"].lower) == 24.0
        assert value(model.comfort_upper[30, "z1"].upper) == 28.0

    def test_no_mask_no_cooling_params(self, cooling_config,
                                       cooling_model_input):
        from contracts import ModelInput
        import numpy as np

        mi = ModelInput(
            demand=cooling_model_input.demand,
            T_ambient=cooling_model_input.T_ambient,
            solar_irradiance=cooling_model_input.solar_irradiance,
            electricity_price=cooling_model_input.electricity_price,
            zone_ids=["z1"], source_ids=["gas_boiler"], storage_ids=[],
            timesteps=list(range(48)),
        )
        from thermanexus.optimization._base_model import _build_base_model
        from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS

        model = _build_base_model(cooling_config, mi, OPERATION_CONSTRAINTS)
        assert not hasattr(model, "comfort_cooling_lo")
        # 供热带保持
        from pyomo.environ import value
        assert value(model.comfort_lower[4, "z1"].lower) == 18.0
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/test_comfort_quality.py -k TestComfortSeasonalBand -v`
Expected: FAIL（`AttributeError: 'ConcreteModel' object has no attribute 'comfort_cooling_lo'`）

- [ ] **Step 3: 实现**

重写 `_comfort.py` 的 `add_comfort_constraint`（保留原 docstring 语义，追加季节段）：

```python
    if not hasattr(model, "x_T_indoor"):
        return

    mask = getattr(model_input, "cooling_mask", None)
    cooling_band = (
        mask is not None
        and len(mask) >= len(model.T)
        and getattr(model, "cooling_mask_param", None) is not None
    )
```

注意：`cooling_mask_param` 由 `_cooling_gate` 在约束注册序中可能后于 C7——**不能依赖它**。改为 C7 自建同名不冲突参数：

```python
    if not hasattr(model, "x_T_indoor"):
        return

    mask = getattr(model_input, "cooling_mask", None)
    cooling_band = mask is not None and len(mask) >= len(model.T)
    if cooling_band:
        sp = float(getattr(getattr(config, "optimization", None),
                           "cooling_setpoint_c", 26.0))
        half = float(model.comfort_T_max.value - model.comfort_T_min.value) / 2.0
        model.comfort_cooling_lo = pyo.Param(initialize=sp - half)
        model.comfort_cooling_hi = pyo.Param(initialize=sp + half)
        model.comfort_cooling_mask = pyo.Param(
            model.T,
            initialize={t: int(mask[t]) for t in model.T},
        )

    def _lower_rule(m: pyo.ConcreteModel, t: int, z: str) -> object:
        if cooling_band and m.comfort_cooling_mask[t]:
            return m.x_T_indoor[t, z] >= m.comfort_cooling_lo
        return m.x_T_indoor[t, z] >= m.comfort_T_min

    def _upper_rule(m: pyo.ConcreteModel, t: int, z: str) -> object:
        if cooling_band and m.comfort_cooling_mask[t]:
            return m.x_T_indoor[t, z] <= m.comfort_cooling_hi
        return m.x_T_indoor[t, z] <= m.comfort_T_max
```

（`t_bounds`/初始条件/`comfort_init` 部分保持原样不动。）

- [ ] **Step 4: 运行确认通过**

Run: `uv run pytest tests/test_comfort_quality.py -k TestComfortSeasonalBand -v`
Expected: PASS（3 passed）

- [ ] **Step 5: 回归 + 提交**

Run: `uv run pytest tests/test_comfort_quality.py tests/test_operation.py tests/test_mpc.py -q` → 全过
```bash
git add thermanexus/optimization/constraints/_comfort.py tests/test_comfort_quality.py
git commit -m "feat(constraints): C7 舒适带季节感知——制冷段切 26±2°C（op/MPC 共享工厂，无 mask 零回归）"
```

---

### Task 3: MPC 容量注入（完成 `_mpc_capacities` 1e9 TODO）

**Files:**
- Modify: `thermanexus/control/mpc.py:17-35`（`_mpc_capacities`）、`:258-290`（`__init__`）、`:358-380`（`_step_lp`）
- Modify: `orchestration/core/planning.py:1486`（`MPCController` 构造）
- Test: `tests/test_mpc.py`

- [ ] **Step 1: 写失败测试**

`tests/test_mpc.py` 追加（放在 TestMPCControllerInit 后）：

```python
class TestMPCCapacityInjection:
    """MPC 容量注入——投资解容量替换 1e9 无界（完成既有 TODO）。"""

    def test_mpc_capacities_override(self):
        from thermanexus.control.mpc import _mpc_capacities

        class _MI:
            source_ids = ["coal_chp", "gas_boiler"]
            zone_ids = ["zone_a", "zone_b"]

        caps = _mpc_capacities(
            config=None, model_input=_MI(),  # type: ignore[arg-type]
            capacities={"coal_chp": {"zone_a": 50.0}},
        )
        assert caps["coal_chp"]["zone_a"] == 50.0
        # 未注入的源/区保持无界（向后兼容）
        assert caps["coal_chp"]["zone_b"] == 1e9
        assert caps["gas_boiler"]["zone_a"] == 1e9

    def test_controller_stores_capacities(self, minimal_config):
        from thermanexus.control.mpc import MPCController

        caps = {"coal_chp": {"zone_a": 50.0}}
        ctrl = MPCController(config=minimal_config, capacities=caps)
        assert ctrl._capacities == caps
```

（`minimal_config` fixture 复用 `TestMPCControllerInit` 内已有的。）

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/test_mpc.py -k TestMPCCapacityInjection -v`
Expected: FAIL（`_mpc_capacities()` 不接受 `capacities` 参数——TypeError）

- [ ] **Step 3: 实现**

`mpc.py` 三处：

```python
def _mpc_capacities(
    config: Config, model_input: ModelInput,
    capacities: dict[str, dict[str, float]] | None = None,
) -> dict[str, dict[str, float]]:
    """固定容量字典 {source: {zone: MW}}——投资解容量注入，缺省无界（1e9）。

    ``capacities`` 为投资 LP 结果（``export_investment_result`` JSON 的
    ``capacities`` 字段，{source: {zone: MW}}）；未覆盖的源/区保持 1e9
    （向后兼容——供热段现状与无投资解路径不变）。
    """
    result: dict[str, dict[str, float]] = {}
    for i in model_input.source_ids:
        result[i] = dict.fromkeys(model_input.zone_ids, 1e9)
    if capacities:
        for src, zones in capacities.items():
            if src not in result:
                continue
            for z, cap in zones.items():
                if z in result[src]:
                    result[src][z] = float(cap)
    return result
```

`__init__` 签名追加参数与存储：

```python
    def __init__(
        self,
        config: Config,
        mode: Literal["lp", "nn"] = "lp",
        forecast_model_path: str | None = None,
        policy_model_path: str | None = None,
        capacities: dict[str, dict[str, float]] | None = None,
    ) -> None:
        ...
        self._capacities = capacities
```

（`...` = 保留原函数体不变，仅追加上述一行。）

`_step_lp` 内调用点：

```python
            fix_capacities(model, _mpc_capacities(self.config, model_input,
                                                  self._capacities))
```

`planning.py:1486` 构造处传入投资解容量（`_ensure_derived_with_solve` 已物化 results 目录）：

```python
    # 投资解容量注入（完成 _mpc_capacities 1e9 TODO——2026-08-05 评审 P0-3）
    capacities: dict[str, dict[str, float]] | None = None
    results_dir = path.parent / "results"
    inv_json = results_dir / f"investment_{scenario_id}.json"
    if inv_json.exists():
        capacities = json.loads(inv_json.read_text(encoding="utf-8")).get(
            "capacities"
        )

    controller = MPCController(
        config=inputs.config,
        mode=mode,  # type: ignore[arg-type]
        forecast_model_path=forecast_model_path,
        policy_model_path=policy_model_path,
        capacities=capacities,
    )
```

（`planning.py` 顶部已 import json——如无则补 `import json`。`path` 变量在函数内已有，`scenario_id` 同。）

- [ ] **Step 4: 运行确认通过**

Run: `uv run pytest tests/test_mpc.py -k TestMPCCapacityInjection -v`
Expected: PASS（2 passed）

- [ ] **Step 5: 回归 + 提交**

Run: `uv run pytest tests/test_mpc.py tests/test_operation.py -q` → 全过
```bash
git add thermanexus/control/mpc.py orchestration/core/planning.py tests/test_mpc.py
git commit -m "feat(mpc): 投资解容量注入 _step_lp——完成 _mpc_capacities 1e9 TODO，调度受真实容量约束"
```

---

### Task 4: `assemble_closed_loop_inputs` 夏季窗口（window 参数 + 峰值制冷周 + 守卫）

**Files:**
- Modify: `orchestration/core/assemble.py:202-300`（`assemble_closed_loop_inputs`）+ 新增纯函数
- Test: `tests/test_mpc_cooling.py`（新文件）

- [ ] **Step 1: 写失败测试（纯函数 `_cooling_window_start`）**

`tests/test_mpc_cooling.py`（新文件）：

```python
"""MPC 制冷段闭环窗口装配测试（spec 2026-08-10-mpc-cooling-window-design）。"""

import numpy as np
import pytest


class TestCoolingWindowStart:
    """峰值制冷周起点：制冷段内 max 168h 块需求（逐区之和）起点。"""

    def test_peak_week_start(self):
        from orchestration.core.assemble import _cooling_window_start

        # 制冷段 = 小时 100..300（mask=1），需求在 150..318 内 168h 块最大
        demand = np.zeros((400, 1))
        demand[100:300, 0] = 10.0
        demand[160:200, 0] = 100.0          # 峰值块
        mask = np.zeros(400)
        mask[100:300] = 1.0
        start = _cooling_window_start(demand, mask, window_hours=168)
        assert 160 <= start <= 160           # 块起点即峰值块首小时

    def test_no_cooling_segment_returns_none(self):
        from orchestration.core.assemble import _cooling_window_start

        demand = np.zeros((200, 1))
        mask = np.zeros(200)                  # 无制冷段
        assert _cooling_window_start(demand, mask, window_hours=168) is None
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/test_mpc_cooling.py -v`
Expected: FAIL（`ImportError: cannot import name '_cooling_window_start'`）

- [ ] **Step 3: 实现（纯函数 + 签名扩展）**

`assemble.py` 顶部追加：

```python
def _cooling_window_start(
    demand: np.ndarray,
    cooling_mask: np.ndarray | None,
    window_hours: int,
) -> int | None:
    """峰值制冷周起点——制冷段内 max 168h 块需求（逐区之和）的首小时。

    None = 无制冷段（mask 缺失或全 0）——调用方回退供热语义。
    """
    if cooling_mask is None or cooling_mask.sum() <= 0:
        return None
    n_z = max(demand.shape[1], 1)
    demand_sum = demand.sum(axis=1)
    best_start: int | None = None
    best_load = -1.0
    cooling_hours = np.flatnonzero(cooling_mask > 0)
    for s in cooling_hours:
        if s + window_hours - 1 > cooling_hours[-1]:
            break
        load = float(demand_sum[s : s + window_hours].sum() / n_z)
        if load > best_load:
            best_load = load
            best_start = s
    return best_start
```

`assemble_closed_loop_inputs` 签名与窗口分支：

```python
def assemble_closed_loop_inputs(
    scenario_id: str,
    n_steps: int,
    horizon: int = 48,
    past_window: int = 72,
    window: str = "heating",
) -> ClosedLoopInputs:
```

函数体内气象/需求装配改为分支（替换原 `load_weather(...)` + `generate_demand_profiles(...)` 两段）：

```python
    _opt_cfg = getattr(config, "optimization", None)
    if window == "cooling":
        if not getattr(_opt_cfg, "cooling_demand", False):
            raise ValueError(
                f"window='cooling' 但场景 {scenario_id} 无 cooling_demand"
            )
        from thermanexus.data.demand import generate_annual_demand

        weather = load_weather(
            lat=lat, lon=lon,
            year=getattr(config.temporal, "year", 2023),
            season_start=config.temporal.heating_season.start,
            season_end=config.temporal.heating_season.end,
            full_year=True,
        )
        demand_dict = generate_annual_demand(
            zones=config.spatial.zones,
            T_out=weather.T_out,
            I_solar=weather.GHI,
            T_indoor=config.comfort.T_max,
            season_start=config.temporal.heating_season.start,
            season_end=config.temporal.heating_season.end,
            timestamps=weather.timestamps,
            cooling_setpoint_c=getattr(_opt_cfg, "cooling_setpoint_c", 26.0),
            absorption_cop=getattr(_opt_cfg, "absorption_cop", 1.0),
            southern_setback=config.comfort.southern_setback,
        )
    else:
        weather = load_weather(
            lat=lat, lon=lon,
            year=getattr(config.temporal, "year", 2023),
            season_start=config.temporal.heating_season.start,
            season_end=config.temporal.heating_season.end,
        )
        demand_dict = generate_demand_profiles(
            zones=config.spatial.zones,
            T_out=weather.T_out,
            I_solar=weather.GHI,
            T_indoor=config.comfort.T_max,
        )
```

切片段替换（原 `model_inputs = [...range(n_capped)]`）：

```python
    window_start = 0
    if window == "cooling":
        mask = getattr(model_input, "cooling_mask", None)
        ws = _cooling_window_start(model_input.demand, mask, n_capped)
        if ws is None:
            raise ValueError("制冷段掩码缺失——冷却窗口无法定位峰值制冷周")
        window_start = ws
    model_inputs = [
        model_input.slice_time(t, t + horizon)
        for t in range(window_start, window_start + n_capped)
    ]
```

`weather_profile` 构造（原 `shifted_weather_profile(weather, n_capped)`）改：

```python
        weather_profile=shifted_weather_profile(
            weather, n_capped, window_start=window_start
        ),
```

其余字段（`n_steps_capped`、`t_min/t_max`、`t_out_recent`）保持原样。`t_min/t_max` 计算若依赖 `weather.T_out` 全量——夏季窗口取全季值即可（`t_out_recent` 同理，全季前 72h）。

- [ ] **Step 4: 运行确认通过**

Run: `uv run pytest tests/test_mpc_cooling.py -v`
Expected: PASS（2 passed）

- [ ] **Step 5: 回归 + 提交**

Run: `uv run ruff check orchestration/core/assemble.py` + `uv run pytest tests/test_pipeline.py -q` → 全过
```bash
git add orchestration/core/assemble.py tests/test_mpc_cooling.py
git commit -m "feat(assemble): 闭环装配支持 window='cooling'——全供暖年 + 峰值制冷周偏移 + 守卫"
```

---

### Task 5: 管线透传 + 模式强制 + 制冷初始状态

**Files:**
- Modify: `orchestration/core/planning.py:1416-1510`（`run_mpc_closed_loop_pipeline`）

- [ ] **Step 1: 改签名 + 模式强制**

```python
async def run_mpc_closed_loop_pipeline(
    scenario_id: str,
    n_steps: int,
    mode: str = "lp",
    backend: SimulatorBackend | None = None,
    window: str = "heating",
) -> dict[str, Any]:
```

函数体开头（`_ensure_derived_with_solve` 之前）：

```python
    if window == "cooling":
        # NN 预留（spec §2.4）：制冷段策略未训练，强制 LP 回退
        mode = "lp"
```

- [ ] **Step 2: 装配调用透传**

```python
    inputs = await asyncio.to_thread(
        assemble_closed_loop_inputs,
        scenario_id,
        n_steps,
        past_window=past_window,
        window=window,
    )
```

- [ ] **Step 3: 制冷初始状态（T_indoor 以冷却设定注入）**

替换 `initial_state = MPCState(...)` 的 `T_indoor` 行：

```python
    _t_indoor_init = (
        float(getattr(getattr(inputs.config, "optimization", None),
                      "cooling_setpoint_c", 26.0))
        if window == "cooling"
        else 0.5 * (inputs.t_min + inputs.t_max)
    )
    initial_state = MPCState(
        T_indoor=[_t_indoor_init] * len(inputs.zone_ids),
        soc=[0.0] * len(inputs.storage_ids),
        T_out_recent=(
            inputs.t_out_recent
            if len(inputs.t_out_recent) == past_window
            else [5.0] * past_window
        ),
    )
```

- [ ] **Step 4: 验证**

Run: `uv run ruff check orchestration/core/planning.py` + `uv run pytest tests/test_mpc.py -q` → 全过
（`window` 默认 "heating" → 零行为变化；orchestration 单测已随重构移除，由 Task 7 实测覆盖。）

- [ ] **Step 5: 提交**

```bash
git add orchestration/core/planning.py
git commit -m "feat(planning): MPC 闭环管线 window 透传 + 制冷强制 LP + 冷却设定初值"
```

---

### Task 6: MPC 制冷段 48h LP 集成测试

**Files:**
- Test: `tests/test_mpc_cooling.py`（追加）

- [ ] **Step 1: 写测试**

```python
class TestMPCCoolingStep:
    """MPC 48h LP 冷却语义：C7 制冷带 + 溴化锂门控 + 容量注入。"""

    @pytest.fixture
    def cooling_config(self):
        # 复用 Task 2 的 cooling_config（吸热式 + 燃气锅炉）
        # ——完整复制 Task 2 fixture，sources 追加 gas_boiler：
        #   gas_boiler: TechnologyOverride(capex 500000, opex_fixed 15000,
        #       opex_variable 120.0, fuel_type="natural_gas", efficiency=0.9,
        #       lifetime_years=20, emission_tCO2_per_MWh=0.202)
        ...

    @pytest.fixture
    def cooling_model_input(self):
        # 复用 Task 2 fixture；demand 改为非零：
        #   demand[0:24, 0] = 50.0（供热段），demand[24:48, 0] = -40.0（制冷段，
        #   负向 = 制冷需求，sign 与 C2 约定一致）
        ...

    def test_chiller_dispatched_in_cooling_segment(self, cooling_config,
                                                   cooling_model_input):
        from thermanexus.control.mpc import MPCController, MPCState

        ctrl = MPCController(
            config=cooling_config,
            capacities={"absorption_chiller": {"z1": 30.0},
                        "gas_boiler": {"z1": 100.0}},
        )
        state = MPCState(T_indoor=[26.0], soc=[0.0],
                         T_out_recent=[30.0] * 72)
        result = ctrl.step(state, 0, model_input=cooling_model_input)
        ch = result.dispatch["absorption_chiller"]["z1"]
        assert ch > 0.0
        assert ch <= 30.0 + 1e-6          # 不超注入容量

    def test_chiller_gated_out_in_heating_segment(self, cooling_config,
                                                  cooling_model_input):
        from thermanexus.control.mpc import MPCController, MPCState

        # 48h 全供热（mask 全 0）
        mi = cooling_model_input
        import copy
        mi_h = copy.replace(mi, cooling_mask=mi.cooling_mask * 0.0)
        ctrl = MPCController(config=cooling_config)
        state = MPCState(T_indoor=[20.0], soc=[0.0],
                         T_out_recent=[2.0] * 72)
        result = ctrl.step(state, 0, model_input=mi_h)
        assert result.dispatch["absorption_chiller"]["z1"] == 0.0
```

注：`ModelInput` 为 dataclass——`copy.replace` 可用（若为 `@dataclass`；否则用 `model_copy`/手工构造，实现时按实际类型调整）。溴化锂在供热段被门控 → 0 出力（供热需求由 gas_boiler 满足）。

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/test_mpc_cooling.py -k TestMPCCoolingStep -v`
Expected: FAIL（溴化锂出力 >0 于供热段或容量超界——修复前 `_mpc_capacities` 1e9 + 无 mask）

- [ ] **Step 3: 实现**

本任务无新实现代码——依赖 Task 1/2/3 的修复生效。若测试暴露注册序/掩码长度问题，修复于对应的工厂/切片处（不新开抽象）。

- [ ] **Step 4: 运行确认通过**

Run: `uv run pytest tests/test_mpc_cooling.py -v`
Expected: PASS（2 + 2 = 4 passed，含 Task 4 用例）

- [ ] **Step 5: 提交**

```bash
git add tests/test_mpc_cooling.py
git commit -m "test(mpc): 制冷段 48h LP 集成——溴化锂门控/调度 + 容量注入 + C7 制冷带"
```

---

### Task 7: wuhan 实测验收（峰值制冷周闭环 + op 全季重跑）

**Files:**
- Create: `scripts/mpc_cooling_verify.py`（小规模实测，直接运行）
- Create: `scripts/sbatch_wuhan_op_fullseason.sbatch`（op 全季重跑）

- [ ] **Step 1: 数据就绪**

```bash
# worktree 内 data 准备（主 checkout 数据经 symlink 共享）
ln -s /home/ZWZ/ZWZ/CP-202611/data/composed data/composed 2>/dev/null || true
ln -s /home/ZWZ/ZWZ/CP-202611/data/external/weather data/external/weather 2>/dev/null || true
mkdir -p data/derived
cp -r /home/ZWZ/ZWZ/CP-202611/data/derived/wuhan-001 data/derived/ 2>/dev/null || true
uv sync --group dev
```

（若主 checkout 缺 wuhan-001 场景：`uv run python scripts/regenerate_scenarios_s2.py --city wuhan-001 --skip-verify`。）

- [ ] **Step 2: 写实测脚本 `scripts/mpc_cooling_verify.py`**

```python
"""MPC 制冷段闭环实测验收（spec §3 验收 2）——wuhan 峰值制冷周 168h。

小规模验证（MPC LP <0.5s/步 × 168 ≈ 分钟级）——直接运行，无需 SLURM。
用法::

    uv run python scripts/mpc_cooling_verify.py
"""

import asyncio
import json
import sys
from pathlib import Path

from orchestration.core.planning import run_mpc_closed_loop_pipeline


def main() -> int:
    scenario_id = "wuhan-001"
    n_steps = 168
    trajectory = asyncio.run(
        run_mpc_closed_loop_pipeline(
            scenario_id, n_steps, mode="lp", window="cooling"
        )
    )
    steps = trajectory.get("steps", trajectory.get("timesteps", []))
    n = len(steps)
    comfort_viol = 0
    chiller_total = 0.0
    chiller_max = 0.0
    for s in steps:
        t_in = s.get("T_indoor", [])
        for v in t_in:
            if v < 24.0 or v > 28.0:      # 制冷带 26±2
                comfort_viol += 1
        ch = 0.0
        dispatch = s.get("dispatch", {})
        for src, zones in dispatch.items():
            if "absorption_chiller" in src:
                ch += sum(zones.values())
        chiller_total += ch
        chiller_max = max(chiller_max, ch)
    out = {
        "scenario_id": scenario_id,
        "window": "cooling",
        "n_steps": n,
        "comfort_violations": comfort_viol,
        "chiller_dispatch_total_mw": round(chiller_total, 1),
        "chiller_dispatch_max_mw": round(chiller_max, 2),
        "status": "ok",
    }
    assert comfort_viol == 0, f"制冷带舒适违规 {comfort_viol}（应 0）"
    assert chiller_total > 0.0, "溴化锂应被调度（制冷段非零出力）"
    Path("data/derived/mpc_cooling_verify_wuhan.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

（`run_mpc_closed_loop_pipeline` 返回 dict 的步字段名——`steps`/`timesteps` 按实际轨迹 schema 取其一；实现时先打印顶层 keys 确认。）

- [ ] **Step 3: 运行实测**

Run: `PYTHONPATH=. uv run python scripts/mpc_cooling_verify.py`
Expected: 输出 `comfort_violations=0`、`chiller_dispatch_total_mw>0`，脚本断言通过
（若墙钟 >30min 改 sbatch 提交——partition=cpu, PYTHONPATH=. uv run python ...）

- [ ] **Step 4: op 全季重跑（C7 修复后）**

创建 `scripts/sbatch_wuhan_op_fullseason.sbatch`：

```bash
#!/bin/bash
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=08:00:00
#SBATCH --output=logs/wuhan_op_fullseason_%A.out
#SBATCH --error=logs/wuhan_op_fullseason_%A.err

# wuhan op 全季重跑——C7 季节感知修复后（旧数字 4.96 亿含夏季错误舒适带）
echo "[$(date)] START wuhan op full-season on $(hostname)"
mkdir -p logs
PYTHONPATH=. uv run python scripts/run_wuhan_full_year_validation.py
echo "[$(date)] DONE"
```

（先读 `scripts/run_wuhan_full_year_validation.py`——若其硬编码供暖年装配 + cooling_demand，直接复用；否则按其模式写等价 runner。）

Run: `sbatch scripts/sbatch_wuhan_op_fullseason.sbatch` → 等完成 → 记录新 op 数字（objective 亿、舒适违规、solver 时间），与旧 4.96 亿对比。

- [ ] **Step 5: 提交（脚本）**

```bash
git add scripts/mpc_cooling_verify.py scripts/sbatch_wuhan_op_fullseason.sbatch
git commit -m "feat(scripts): wuhan 制冷段 MPC 实测验收 + op 全季重跑（C7 修复后）"
```

---

### Task 8: 文档注记 + 版本 bump

**Files:**
- Modify: `docs/deliverables/report.md`（wuhan 数字注记）、`docs/superpowers/specs/2026-08-08-layer2-southern-cooling-model-design.md`（§5 验收状态）、`pyproject.toml`（0.1.41 → 0.1.42）

- [ ] **Step 1: 收集 Task 7 数字**（MPC 闭环舒适违规/溴化锂调度、op 全季新 objective）→ 填入报告注记：

```
- MPC 制冷段闭环（wuhan 峰值制冷周 168h）：溴化锂被调度、舒适违规 0（制冷带 26±2°C）
- wuhan op 全季（C7 季节感知后）：<新数字> 亿（原 4.96 亿含夏季错误舒适带——注记演进）
```

- [ ] **Step 2: layer2 spec §5 验收状态回填**（"MPC 闭环制冷段运行（冷却模式）" → 已完成 + commit 引用）

- [ ] **Step 3: 版本 bump**：`pyproject.toml` `version = "0.1.42"`（四处口径：pyproject.toml 版本字段 + 若 frontend/package.json 同步则一并）

- [ ] **Step 4: 回归 + 提交**

Run: `uv run pytest -q`（全量 ~2000）→ 全过（负载/IPM 毒化 flake 隔离复跑）
```bash
git add pyproject.toml docs/deliverables/report.md docs/superpowers/specs/2026-08-08-layer2-southern-cooling-model-design.md
git commit -m "docs(report)+chore(version): wuhan 制冷段 MPC 闭环与 op 全季数字注记（C7 修复后），0.1.42"
```

---

## Self-Review 记录

- **Spec 覆盖**：① mask 传播 → Task 1；② 容量注入 → Task 3；③ C7 季节感知 → Task 2；窗口装配/峰值周/守卫 → Task 4；透传/强制 LP/初值 → Task 5；测试 → Task 6；wuhan 实测 + op 重跑 → Task 7；注记/版本 → Task 8。无缺口。
- **占位符**：无 TBD/TODO（Task 6/7 中两处"按实际 schema 调整"为显式实现时核对点，非占位）。
- **类型一致**：`_mpc_capacities(config, model_input, capacities=None)` 三处调用一致；`window` 参数在 assemble/planning 签名一致；`capacities` {src:{zone:MW}} 与 `export_investment_result` JSON 字段、`fix_capacities` 入参一致。
