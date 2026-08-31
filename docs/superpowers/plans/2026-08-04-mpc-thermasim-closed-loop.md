# MPC ↔ ThermaSim 闭环联动实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

> **⚠️ 单位域修正注记（2026-08-05，C1 merge gate）**：实证确认 **LP 全链路 = MW 域**（spec §4 修正版）。本计划初稿基于错误的"kW 域"论断（Task 1 的 ×1000、Task 2/3 的 ÷1000 已在修正 commit 99e769b / 6e4a667 / 53d2ff9 中撤销）。**Task 1/2/3 段落中的换算代码为历史文本，以实现态为准**（`_mpc_capacities` 无界 1e9、物化 MW→MW 直接、validate MW→MW 直接）。Task 4 的闭环代码已同步为无换算。执行后续任务时以本注记 + spec §4 为准，勿照抄历史文本中的换算。

**Goal:** 让 `/mpc/run` 支持 `simulation: "thermasim"` 模式——MPC 每步调度经 ControlCommand 驱动 thermasim 2R1C 高保真仿真，Observation 回喂 MPCState（同源气象、derived 链补全、单位域实证）。

**Architecture:** 新建 `thermanexus/orchestration/` 子包（依赖 data/+forge/+control/，零 HTTP）：`assemble.py` 做同源气象装配 + derived 懒物化，`mpc_closed_loop.py` 做闭环循环（SimulatorBackend protocol 注入）。api/ 薄层：`thermasim_client.py` 提供 ThermasimBackend HTTP 实现，`routes/mpc.py` 加 simulation 参数接线。评审 P0 修复（修正版）：`_mpc_capacities` 无界化（max_load_mw 为单站上限非 fleet 装机）、观测值替代损坏的 1R1C 预测、MPC LP 非 optimal 显式报错（不静默 fallback）、边界 MW→MW 无换算。

**Tech Stack:** Python 3.14, Pyomo + HiGHS (LP), httpx (HTTP client), FastAPI, Pydantic v2, pytest, ruff, mypy --strict

**Spec:** `docs/superpowers/specs/2026-08-04-mpc-thermasim-closed-loop-design.md`（§4 为 2026-08-05 修正版）

---

## File Structure

| 文件 | 职责 | 动作 |
|------|------|------|
| `thermanexus/control/mpc.py` | `_mpc_capacities` 无界化（2026-08-05 修正）、`MPCStepResult.status`、`_step_lp` 设 status | 修改 |
| `thermanexus/orchestration/__init__.py` | 公开 API 导出 | 新建 |
| `thermanexus/orchestration/assemble.py` | `load_techno_economic`、`shifted_weather_profile`（从 validate.py 迁移）、`materialize_derived`、`ensure_derived`、`assemble_closed_loop_inputs`、`ClosedLoopInputs` | 新建 |
| `thermanexus/orchestration/mpc_closed_loop.py` | `SimulatorBackend` protocol、`run_mpc_closed_loop`、`ClosedLoopResult` | 新建 |
| `thermanexus/api/thermasim_client.py` | `ThermasimBackend`（HTTP 适配器，init 发 city）+ `ThermasimUnavailableError` | 修改 |
| `thermanexus/api/schemas.py` | `MPCRequest.simulation` 字段 | 修改 |
| `thermanexus/api/routes/mpc.py` | `_run_mpc_thermasim_pipeline`（async）+ 异常映射（503/404/500） | 修改 |
| `thermanexus/api/routes/validate.py` | 引用 `shifted_weather_profile`（迁移）+ dispatch ÷1000 单位修复 | 修改 |
| `tests/test_mpc.py` | `_mpc_capacities` 单位用例 + `MPCStepResult.status` | 修改 |
| `tests/test_orchestration/__init__.py`, `test_assemble.py`, `test_closed_loop.py` | orchestration 单测（fake backend） | 新建 |
| `tests/test_api_mpc.py` | thermasim 模式用例（200/503/404） | 修改 |
| `tests/test_api/test_validate.py` | `sourceSetpoints` 断言随单位修复更新 | 修改 |
| `CLAUDE.md`, `thermanexus/api/CLAUDE.md` | 依赖图 + 模块清单 | 修改 |

任务依赖：Task 4 依赖 Task 1（status 字段）；Task 3 依赖 Task 2 建的包目录；Task 6 依赖 Task 3/4/5。

---

### Task 1: control/ 单位修复 + MPCStepResult.status（评审 P0-3）

**Files:**
- Modify: `thermanexus/control/mpc.py:19-38`（`_mpc_capacities`）、`:60-77`（`MPCStepResult`）、`:277-346`（`_step_lp`）
- Test: `tests/test_mpc.py`（追加 `TestMPCCapacitiesUnit` + status 用例）

- [ ] **Step 1: 写失败测试**（`tests/test_mpc.py` 末尾追加）

```python
class TestMPCCapacitiesUnit:
    """_mpc_capacities 单位一致性（评审 P0-3）：max_load_mw 名义 MW → LP kW 域 ×1000。"""

    def test_capacity_mw_converted_to_kw_domain(self):
        from thermanexus.control.mpc import _mpc_capacities

        class _SourceParams:
            max_load_mw = 300.0
            decay_schedule = None

        class _TechnoEconomic:
            source_params = {"coal_chp": _SourceParams()}

        class _Config:
            techno_economic = _TechnoEconomic()

        class _ModelInput:
            source_ids = ["coal_chp"]
            zone_ids = ["0", "1"]

        caps = _mpc_capacities(_Config(), _ModelInput())  # type: ignore[arg-type]
        # max_load_mw=300（MW）→ LP kW 域 = 300_000 kW
        assert caps["coal_chp"]["0"] == pytest.approx(300_000.0)
        assert caps["coal_chp"]["1"] == pytest.approx(300_000.0)

    def test_capacity_applies_decay_schedule(self):
        from thermanexus.control.mpc import _mpc_capacities

        class _SourceParams:
            max_load_mw = 300.0
            decay_schedule = [0.9]

        class _TechnoEconomic:
            source_params = {"gas_boiler": _SourceParams()}

        class _Config:
            techno_economic = _TechnoEconomic()

        class _ModelInput:
            source_ids = ["gas_boiler"]
            zone_ids = ["0"]

        caps = _mpc_capacities(_Config(), _ModelInput())  # type: ignore[arg-type]
        assert caps["gas_boiler"]["0"] == pytest.approx(270_000.0)

    def test_missing_tech_params_unbounded(self):
        from thermanexus.control.mpc import _mpc_capacities

        class _Config:
            techno_economic = None

        class _ModelInput:
            source_ids = ["coal_chp"]
            zone_ids = ["0"]

        caps = _mpc_capacities(_Config(), _ModelInput())  # type: ignore[arg-type]
        assert caps["coal_chp"]["0"] == 1e9


class TestMPCStepResultStatus:
    """MPCStepResult.status：闭环断言 LP 可行性的依据（评审 P0-3）。"""

    def test_status_defaults_optimal(self):
        from thermanexus.control.mpc import MPCStepResult

        result = MPCStepResult(dispatch={}, T_indoor_pred=[], soc_pred=[])
        assert result.status == "optimal"
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/test_mpc.py -v -k "MPCCapacitiesUnit or MPCStepResultStatus"`
Expected: 4 个 FAIL（`assert 300 == approx(300000)`、`AttributeError: MPCStepResult has no attribute 'status'`）

- [ ] **Step 3: 实现修复**（`thermanexus/control/mpc.py`）

`_mpc_capacities` 容量换算（注释更新）：

```python
def _mpc_capacities(
    config: Config, model_input: ModelInput
) -> dict[str, dict[str, float]]:
    """固定容量字典 {source: {zone: kW}}——max_load_mw × 首年衰减。

    max_load_mw 名义单位 MW；LP 全链路（demand/dispatch）实际运行在 kW 域
    （评审 P0-3 单位修复，2026-08-04）→ ×1000 换算，否则真实场景总容量
    ~700 kW < 需求 1820-4500 kW → LP infeasible → 静默等分 fallback。
    与 _base_model 默认 x_capacity 语义对齐：SourceParams 缺失时回退 1e9
    （保持无界行为）。
    """
    te = config.techno_economic
    capacities: dict[str, dict[str, float]] = {}
    for i in model_input.source_ids:
        cap: float = 1e9
        if te is not None:
            sp = te.source_params.get(i)
            if sp is not None:
                cap = sp.max_load_mw * 1000.0  # MW → kW（LP 域）
                if sp.decay_schedule:
                    cap *= sp.decay_schedule[0]
        capacities[i] = dict.fromkeys(model_input.zone_ids, cap)
    return capacities
```

`MPCStepResult` dataclass 加字段 + docstring 补 status（`:60-77`）：

```python
@dataclass
class MPCStepResult:
    """Single-step MPC control output.

    Attributes
    ----------
    dispatch : dict[str, dict[str, float]]
        Dispatch schedule: {source_id: {zone_id: MW}} for the first control hour.
    T_indoor_pred : list[float]
        Predicted indoor temperature after 1h [deg C]. Length = n_zones.
    soc_pred : list[float]
        Predicted SOC after 1h [MWh]. Length = n_storages.
    status : str
        "optimal"（LP 求解成功）或 "fallback"（LP 不可行/异常 → 等分调度）。
        thermasim 闭环断言该字段，非 optimal 显式报错（评审 P0-3）。
    """

    dispatch: dict[str, dict[str, float]]
    T_indoor_pred: list[float]
    soc_pred: list[float]
    status: str = "optimal"
```

`_step_lp`（`:277-346`）：solve 后设置 status。修改为：

```python
        dispatch_dict: dict[str, dict[str, float]] = {}
        step_status = "optimal"
        try:
            from thermanexus.optimization._base_model import _build_base_model
            from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS
            from thermanexus.optimization.operation import fix_capacities
            from thermanexus.optimization.solver import extract_dispatch, solve

            model = _build_base_model(
                self.config, model_input, OPERATION_CONSTRAINTS
            )
            # Fix installed capacities (max_load_mw × decay) so the MPC LP
            # cannot schedule beyond the fleet — default x_capacity is 1e9.
            fix_capacities(model, _mpc_capacities(self.config, model_input))
            solved = solve(model, "cost", solver_timeout_s=5)
            if solved.status not in ("ok", "optimal"):
                dispatch_dict = self._fallback_dispatch(state, model_input)
                step_status = "fallback"
            else:
                dr = extract_dispatch(model)
                # Extract first-hour dispatch from solution (MPC executes only
                # the first control timestep; the 48h horizon is for feasibility).
                for src_id in model_input.source_ids:
                    dispatch_dict[src_id] = {}
                    for z_id in model_input.zone_ids:
                        vals = dr.dispatch.get(src_id, {}).get(z_id, None)
                        dispatch_dict[src_id][z_id] = vals[0] if vals else 0.0

        except (ImportError, Exception):
            dispatch_dict = self._fallback_dispatch(state, model_input)
            step_status = "fallback"

        # Predict next state via 1R1C update
        T_indoor_pred = []
        for z_idx, T_in in enumerate(state.T_indoor):
            T_out = model_input.T_ambient[t % len(model_input.T_ambient)]
            I_sol = model_input.solar_irradiance[t % len(model_input.solar_irradiance)]
            total_dispatch = sum(
                dispatch_dict.get(src, {}).get(
                    model_input.zone_ids[z_idx], 0.0
                )
                for src in model_input.source_ids
            )
            T_next = _update_building_state(
                T_indoor_before=T_in,
                dispatch_mw=total_dispatch,
                T_outdoor=float(T_out),
                I_solar=float(I_sol),
            )
            T_indoor_pred.append(T_next)

        # Predict SOC (simplified: maintain current SOC)
        soc_pred = list(state.soc)

        return MPCStepResult(
            dispatch=dispatch_dict,
            T_indoor_pred=T_indoor_pred,
            soc_pred=soc_pred,
            status=step_status,
        )
```

- [ ] **Step 4: 运行确认通过**

Run: `uv run pytest tests/test_mpc.py -v -k "MPCCapacitiesUnit or MPCStepResultStatus"`
Expected: 4 个 PASS

- [ ] **Step 5: 回归 + Commit**

Run: `uv run pytest tests/test_mpc.py -v`
Expected: 全 PASS（原有用例不受影响——status 有默认值）

```bash
git add thermanexus/control/mpc.py tests/test_mpc.py
git commit -m "fix(control): MPC 容量 MW→kW 换算 + MPCStepResult.status（评审 P0-3）
LP 全链路 kW 域 vs max_load_mw 名义 MW → 真实场景容量不足 infeasible 静默 fallback；
status 字段供 thermasim 闭环断言，不静默"
```

---

### Task 2: orchestration 包骨架 + derived 懒物化（materialize_derived）

**Files:**
- Create: `thermanexus/orchestration/assemble.py`、`tests/test_orchestration/__init__.py`、`tests/test_orchestration/test_assemble.py`
- Reuse（零改动）：`thermanexus/forge/derived_writer.py` 的 `write_derived`、`contracts/sim_spec.py`

- [ ] **Step 1: 写失败测试**（`tests/test_orchestration/test_assemble.py`）

```python
"""orchestration.assemble — derived 物化与防御断言（spec §4/§5）。"""

from __future__ import annotations

import json

import pytest

from contracts import ScenarioModel

SAMPLE_SCENARIO = {
    "meta": {
        "id": "test-001",
        "name": "测试城市",
        "description": "test",
        "base_preset": "default",
        "created": "2026-08-04",
        "tags": ["test"],
    },
    "spatial": {
        "zones": [
            {
                "id": "0",
                "name": "Zone 0",
                "building_archetypes": [],
                "siting": {},
                "existing_sources": {},
            }
        ],
        "network": {"pipes": [], "pump_max_head_m": 50.0, "pump_efficiency": 0.72},
        "heat_source_sites": [],
    },
    "temporal": {
        "heating_season": {"start": "11-15", "end": "03-01"},
        "time_resolution_h": 1,
        "n_typical_days": 12,
    },
    "comfort": {"T_min": 18.0, "T_max": 22.0},
    "economic": {
        "discount_rate": 0.05,
        "fuel_prices": {
            "natural_gas_CNY_per_MWh": 200.0,
            "biomass_CNY_per_MWh": 180.0,
            "coal_CNY_per_MWh": 120.0,
        },
        "electricity_price_CNY_per_MWh": 600.0,
        "grid_emission_factor_tCO2_per_MWh": 0.6,
        "electricity_price_profile": None,
        "carbon_price_CNY_per_tCO2": 0.0,
    },
    "network_params": {
        "supply_temp_C": 75.0,
        "return_temp_C": 45.0,
        "ground_temp_C": 10.0,
        "heat_loss_coefficient_W_per_mK_default": 0.6,
    },
    "technologies": {
        "sources": {"coal_chp": {"enabled": True, "is_existing": True, "overrides": {}}},
        "storage": {"water_tank": {"enabled": True, "is_existing": False, "overrides": {}}},
    },
    "optimization": {"pareto": False, "pareto_points": 10, "solver_timeout_s": 600},
    "demand_source": "physics",
}


def _scenario() -> ScenarioModel:
    return ScenarioModel.model_validate(SAMPLE_SCENARIO)


class TestMaterializeDerived:
    def test_writes_four_files_with_sites(self, tmp_path):
        from thermanexus.orchestration.assemble import materialize_derived

        out = materialize_derived(
            _scenario(),
            {"coal_chp": {"0": 2773.5628}},
            tmp_path,
        )
        for name in ("sources.json", "pipes.json", "storage.json", "network.json"):
            assert (out / name).is_file(), name

        raw = json.loads((out / "sources.json").read_text(encoding="utf-8"))
        assert raw[0]["source_id"] == "site_0_coal_chp"
        assert raw[0]["node"] == "0"
        # kW → MW 换算
        assert raw[0]["capacity_MW"] == pytest.approx(2.7735628)

    def test_zero_capacity_site_skipped(self, tmp_path):
        from thermanexus.orchestration.assemble import materialize_derived

        out = materialize_derived(
            _scenario(),
            {"coal_chp": {"0": 0.0}},
            tmp_path,
        )
        raw = json.loads((out / "sources.json").read_text(encoding="utf-8"))
        assert raw == []

    def test_rejects_mw_domain_capacities(self, tmp_path):
        """防御断言（评审 P1-3）：峰值 ≥ 1e5 视为单位漂移，拒绝物化。"""
        from thermanexus.orchestration.assemble import materialize_derived

        with pytest.raises(ValueError, match="kW 域上限"):
            materialize_derived(
                _scenario(),
                {"coal_chp": {"0": 300_000.0}},
                tmp_path,
            )
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/test_orchestration/test_assemble.py -v`
Expected: 3 个 FAIL（`ModuleNotFoundError: No module named 'thermanexus.orchestration'`）

- [ ] **Step 3: 实现**（创建 `thermanexus/orchestration/assemble.py`）

```python
"""orchestration.assemble — 闭环装配：同源气象 + derived 物化。

职责（spec §3/§4/§5）：把 scenario + LP 结果装配成可仿真的闭环输入。
零 HTTP（SimulatorBackend 由 api/ 注入闭环循环）。
"""

from __future__ import annotations

import json
from pathlib import Path

from contracts import ScenarioModel, TechnoEconomicConfig
from contracts.scenario import HeatSourceSite
from thermanexus.forge.derived_writer import write_derived

# LP 结果容量单位防御上限（评审 P1-3）：实测 kW 量级（xian-001 峰值 ~1e4）。
# 若峰值 ≥ 1e5，视为单位语义已漂移（曾多次单位修复），拒绝物化避免 1000× 错误。
_LP_UNIT_GUARD_KW = 1e5

_DERIVED_FILES = ("sources.json", "pipes.json", "storage.json", "network.json")


def _assert_kw_domain(capacities_kw: dict[str, dict[str, float]]) -> None:
    """防御断言：capacities 峰值 < 1e5 才按 kW 处理。"""
    peak = max(
        (v for zones in capacities_kw.values() for v in zones.values()),
        default=0.0,
    )
    if peak >= _LP_UNIT_GUARD_KW:
        raise ValueError(
            f"LP capacities 峰值 {peak} 超 kW 域上限 {_LP_UNIT_GUARD_KW}"
            "——results 单位语义可能已漂移（spec §4 单位一致性）"
        )


def materialize_derived(
    scenario: ScenarioModel,
    capacities_kw: dict[str, dict[str, float]],
    out_dir: str | Path,
    catalogue: TechnoEconomicConfig | None = None,
) -> Path:
    """LP 结果 + scenario → derived 四 JSON（spec §5 三步）。

    Parameters
    ----------
    scenario : ScenarioModel
        规划场景（heat_source_sites 可为空——站点由 LP 结果物化）。
    capacities_kw : dict
        LP 投资解容量 ``{tech: {zone: kW}}``（results/investment_*.json）。
    out_dir : path
        ``data/derived/{scenario_id}/`` 目录。
    catalogue : TechnoEconomicConfig or None
        技术目录默认值，透传给 ``write_derived``。

    Returns
    -------
    Path
        写入目录。
    """
    _assert_kw_domain(capacities_kw)

    # ① sites 物化 + 容量重组 {site_id: capacity_MW}（kW → MW）
    sites: list[HeatSourceSite] = []
    capacities_mw: dict[str, float] = {}
    for tech, zones in capacities_kw.items():
        for zone, cap_kw in zones.items():
            if cap_kw <= 0:
                continue
            cap_mw = cap_kw / 1000.0
            site_id = f"site_{zone}_{tech}"
            sites.append(
                HeatSourceSite(
                    id=site_id,
                    name=f"{tech} 站 {zone}",
                    technology=tech,
                    max_capacity_mw=cap_mw,
                )
            )
            capacities_mw[site_id] = cap_mw

    # ② scenario 副本（heat_source_sites 物化；管道/网络取既有值）
    scenario_copy = scenario.model_copy(
        update={
            "spatial": scenario.spatial.model_copy(
                update={"heat_source_sites": sites}
            )
        }
    )

    # ③ 写盘（write_derived 内部 scenario_to_derived 的 sites 遍历照常工作）
    return write_derived(scenario_copy, capacities_mw, out_dir, catalogue=catalogue)


def ensure_derived(scenario: ScenarioModel, derived_dir: Path) -> None:
    """懒物化（spec §5 触发）：四 JSON 任一缺失 → LP 结果 + scenario 写盘。

    ``thermasim.data.derived.load_derived`` 对缺失文件静默兜底——只查一个
    文件会静默退化为 default_design 单锅炉，故四 JSON 任一缺失即物化。

    Parameters
    ----------
    scenario : ScenarioModel
        规划场景。
    derived_dir : Path
        ``data/derived/{scenario_id}/`` 目录。

    Raises
    ------
    FileNotFoundError
        缺少 ``results/investment_{id}.json``（需先跑 /optimize）。
    """
    if all((derived_dir / f).is_file() for f in _DERIVED_FILES):
        return
    results_file = derived_dir / f"results/investment_{scenario.meta.id}.json"
    if not results_file.is_file():
        raise FileNotFoundError(
            f"缺少 LP 投资解 {results_file}——请先运行 /optimize 生成"
        )
    raw = json.loads(results_file.read_text(encoding="utf-8"))
    capacities_kw: dict[str, dict[str, float]] = raw.get("capacities", {})
    if not capacities_kw:
        raise ValueError(f"{results_file} 无 capacities 字段")
    materialize_derived(scenario, capacities_kw, derived_dir)
```

- [ ] **Step 4: 运行确认通过**

Run: `uv run pytest tests/test_orchestration/test_assemble.py -v`
Expected: 3 个 PASS

- [ ] **Step 5: Commit**

```bash
git add thermanexus/orchestration/ tests/test_orchestration/
git commit -m "feat(orchestration): derived 懒物化——LP 结果 + scenario → 四 JSON
物化 sites（含 name 必填）、kW→MW 换算、防御断言防单位漂移（评审 P1-2/1-3）"
```

---

### Task 3: 同源气象装配 + validate.py 共享迁移与单位修复

**Files:**
- Create: `thermanexus/orchestration/assemble.py`（追加 `load_techno_economic`、`shifted_weather_profile`、`assemble_closed_loop_inputs`、`ClosedLoopInputs`）
- Modify: `thermanexus/api/routes/validate.py:45-51`（删本地 `_load_techno_economic`，改 import）、`:99-126`（删本地 `_shifted_weather_profile`，改 import）、`:198`（`shifted_weather_profile`）、`:204-208`（dispatch ÷1000 单位修复）
- Modify: `tests/test_api/test_validate.py:158-163`（`sourceSetpoints` 断言 ÷1000）

- [ ] **Step 1: 写失败测试**（`tests/test_orchestration/test_assemble.py` 追加）

```python
class _FakeWeather:
    """Minimal WeatherData stand-in（与 test_validate.py 同构）。"""

    T_out = [float(v) for v in range(100)]  # noqa: N815 — 领域记号
    GHI = [0.0] * 100
    wind_speed = [1.0] * 100


class TestShiftedWeatherProfile:
    def test_72h_lead_in_plus_window(self):
        from thermanexus.orchestration.assemble import shifted_weather_profile

        profile = shifted_weather_profile(_FakeWeather(), window=24)
        assert len(profile.timesteps) == 72 + 24
        # 前置段 = 季节末 72h（热惯性初始化），窗口段 = 季节开头
        assert profile.T_ambient[0] == pytest.approx(99.0)   # 季节末 T_out[-1]
        assert profile.T_ambient[72] == pytest.approx(0.0)   # 窗口第 0 小时


class TestAssembleClosedLoopInputs:
    @pytest.mark.skipif(
        not Path("data/derived/xian-001/scenario.json").is_file(),
        reason="xian-001 scenario.json missing",
    )
    def test_xian_same_source_weather_and_slices(self):
        from thermanexus.orchestration.assemble import assemble_closed_loop_inputs

        inputs = assemble_closed_loop_inputs("xian-001", n_steps=24)
        assert len(inputs.model_inputs) == 24
        assert len(inputs.zone_ids) == 13
        # WeatherProfile = 72h 前置 + n_steps 窗口（同源：T_ambient 与 model_input 一致）
        assert len(inputs.weather_profile.timesteps) == 72 + 24
        assert inputs.weather_profile.T_ambient[72] == pytest.approx(
            float(inputs.model_inputs[0].T_ambient[0])
        )
        assert inputs.n_steps_capped == 24
```

（`Path` 需在文件顶部 import：`from pathlib import Path`——Step 1 的测试文件已 import json/pytest，追加 import）

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/test_orchestration/test_assemble.py -v -k "ShiftedWeatherProfile or AssembleClosedLoopInputs"`
Expected: FAIL（`ImportError: cannot import name 'shifted_weather_profile'`）

- [ ] **Step 3: 实现**（`thermanexus/orchestration/assemble.py` 追加；validate.py 迁移）

在 assemble.py 追加（`from __future__ import annotations` 已有；补 import：`from dataclasses import dataclass`、`from typing import Any`、`from contracts import WeatherProfile`）：

```python
def load_techno_economic() -> dict[str, Any]:
    """Load techno-economic catalogue from the default location."""
    path = Path("data/resources/techno_economic.json")
    if not path.exists():
        return {"source_params": {}, "storage_params": {}}
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def shifted_weather_profile(weather: Any, window: int) -> WeatherProfile:
    """构造 ThermaSim init 天气——前置 72h 预热段 + 窗口期对齐。

    引擎 warm-up 72h 消费 weather idx 0..71，之后命令步 ti 读 idx 72+ti
    （engine._timestep 每步 +1，天气按 min(_timestep, T-1) 索引）。
    前置段取季节末尾 72h（热惯性初始化合理），窗口段取季节开头 window 小时
    → 命令 ti 对应天气小时 ti，与 LP 基线时间线一致。

    （2026-08-04 从 thermanexus/api/routes/validate.py 迁移共享。）

    Parameters
    ----------
    weather : WeatherData
        全季节天气（T_out/GHI/wind_speed 列表）。
    window : int
        仿真窗口小时数。

    Returns
    -------
    WeatherProfile
        timesteps = 72 + window 的天气（前置段 + 窗口段）。
    """
    prepend = 72
    t_out = list(weather.T_out)
    ghi = list(weather.GHI)
    wind = list(weather.wind_speed)
    # 显式 alias 构造：mypy（pydantic 2.13 内置集成）只认 TAmbient=/GHI=
    return WeatherProfile(
        timesteps=list(range(prepend + window)),
        TAmbient=(t_out[-prepend:] + t_out[:window]),
        GHI=(ghi[-prepend:] + ghi[:window]),
        wind_speed=(wind[-prepend:] + wind[:window]),
    )


@dataclass
class ClosedLoopInputs:
    """MPC 闭环装配输入（同源气象，spec §3）。"""

    config: Any
    model_inputs: list[Any]                  # 每步 horizon 切片（MPC step 输入）
    zone_ids: list[str]
    storage_ids: list[str]
    weather_profile: WeatherProfile          # thermasim init（72h 前置 + 窗口）
    n_steps_capped: int                      # 实际仿真步数（封顶后）
    horizon: int
    t_min: float
    t_max: float


def assemble_closed_loop_inputs(
    scenario_id: str,
    n_steps: int,
    horizon: int = 48,
) -> ClosedLoopInputs:
    """同源气象装配：load_weather → demand → ModelInput → 切片 + WeatherProfile。

    一份真实气象同时驱动 MPC 侧（demand/ModelInput）与 thermasim 侧
    （WeatherProfile + 72h 预热）——控制变量成立（spec §3 决策 4）。

    Parameters
    ----------
    scenario_id : str
        场景 id（data/derived/{id}/scenario.json）。
    n_steps : int
        请求的仿真步数（会按季节长度封顶）。
    horizon : int
        MPC 控制时域（切片长度），默认 48。

    Returns
    -------
    ClosedLoopInputs
        闭环装配输入。

    Raises
    ------
    FileNotFoundError
        场景 JSON 不存在。
    """
    from contracts import ModelInput, scenario_to_config  # noqa: F401
    from thermanexus.api.routes._paths import scenario_path
    from thermanexus.data.demand import generate_demand_profiles
    from thermanexus.data.pipeline import assemble_model_input
    from thermanexus.data.station_registry import station_to_latlon
    from thermanexus.data.weather import load_weather

    path = scenario_path(scenario_id)
    if not path.exists():
        raise FileNotFoundError(f"Scenario '{scenario_id}' not found")

    scenario = ScenarioModel.model_validate(
        json.loads(path.read_text(encoding="utf-8"))
    )
    tech_econ = TechnoEconomicConfig.model_validate(load_techno_economic())
    config = scenario_to_config(scenario, tech_econ)

    station_id = config.meta.station_id
    resolved = station_to_latlon(station_id)
    lat, lon = resolved if resolved else (40.0, 116.0)

    weather = load_weather(
        lat=lat,
        lon=lon,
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
    model_input = assemble_model_input(config, weather, demand_dict, None)

    total_horizon = model_input.n_timesteps
    n_capped = min(n_steps, max(total_horizon - horizon, 0))
    if n_capped <= 0:
        n_capped = min(n_steps, total_horizon)
    model_inputs = [
        model_input.slice_time(t, t + horizon) for t in range(n_capped)
    ]

    return ClosedLoopInputs(
        config=config,
        model_inputs=model_inputs,
        zone_ids=[z.id for z in config.spatial.zones],
        storage_ids=list(config.technologies.storage.keys()),
        weather_profile=shifted_weather_profile(weather, n_capped),
        n_steps_capped=n_capped,
        horizon=horizon,
        t_min=float(config.comfort.T_min),
        t_max=float(config.comfort.T_max),
    )
```

validate.py 迁移（`thermanexus/api/routes/validate.py`）：

- 删除本地 `_load_techno_economic`（`:45-51`）与 `_shifted_weather_profile`（`:99-126`），顶部 import 改为：

```python
from thermanexus.orchestration.assemble import (
    load_techno_economic,
    shifted_weather_profile,
)
```

- 调用点 `:198`：`profile = shifted_weather_profile(weather, window)`
- docstring `:183` 引用 `_shifted_weather_profile` → `shifted_weather_profile`

**单位修复**（`_run_thermasim_closed_loop`，`:204-208`）——LP 调度 kW → ControlCommand MW 契约（评审 P0-1/P1-5）：

```python
        for ti in range(window):
            command = ControlCommand(
                timestep=ti,
                source_setpoints={
                    i: dispatch_by_source[i][ti] / 1000.0 for i in src_ids
                },
            )
```

- [ ] **Step 4: 更新 test_validate.py 断言 + 运行**

`tests/test_api/test_validate.py` `_fake_step` 断言（`:158-163`）：

```python
    async def _fake_step(command: dict) -> dict:
        ti = int(command["timestep"])
        assert command["sourceSetpoints"] == {"coal_chp": (10.0 + ti) / 1000.0}
        return {
            "timestep": ti,
            "nodeTemperatures": {},
            "pipeFlows": {},
            "storageSoc": {},
            "zoneIndoorTemps": {"0": 20.0 + ti, "1": 19.0 + ti},
        }
```

Run: `uv run pytest tests/test_api/test_validate.py tests/test_orchestration/test_assemble.py -v`
Expected: 全 PASS（含 xian-001 skipif 用例——数据存在时 3+2 个断言通过）

- [ ] **Step 5: 回归 + Commit**

Run: `uv run pytest tests/test_api/ tests/test_api_mpc.py -v`
Expected: 全 PASS（validate 其余用例不受影响）

```bash
git add thermanexus/orchestration/assemble.py thermanexus/api/routes/validate.py tests/test_api/test_validate.py tests/test_orchestration/
git commit -m "feat(orchestration): 同源气象装配 + shifted_weather_profile 共享
迁移 validate.py 引用；顺带修 validate 闭环 kW→MW 单位 bug（评审 P0-1/P1-5，
该闭环从未端到端跑过因此此前未暴露）"
```

---

### Task 4: 闭环循环（SimulatorBackend + run_mpc_closed_loop）

**Files:**
- Create: `thermanexus/orchestration/mpc_closed_loop.py`、`tests/test_orchestration/test_closed_loop.py`
- Depends: Task 1（`MPCStepResult.status`）

- [ ] **Step 1: 写失败测试**（`tests/test_orchestration/test_closed_loop.py`）

```python
"""orchestration.mpc_closed_loop — 闭环循环测试（fake backend，零 HTTP）。"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from contracts import ControlCommand, Observation, WeatherProfile
from thermanexus.control.mpc import MPCState, MPCStepResult
from thermanexus.orchestration.mpc_closed_loop import run_mpc_closed_loop


class FakeBackend:
    """内存仿真器：warm-up 返回给定观测，step 按命令返回观测。"""

    def __init__(self, init_obs: Observation) -> None:
        self._init_obs = init_obs
        self.commands: list[ControlCommand] = []
        self.init_calls: list[tuple[str, str]] = []
        self._step_index = 0

    async def init(self, *, city: str, scenario_id: str,
                   weather_profile: WeatherProfile) -> Observation:
        self.init_calls.append((city, scenario_id))
        return self._init_obs

    async def step(self, command: ControlCommand) -> Observation:
        self.commands.append(command)
        ti = self._step_index
        self._step_index += 1
        return Observation(
            timestep=command.timestep,
            zone_indoor_temps={"0": 20.0 + ti, "1": 19.0 + ti},
            storage_soc={},
        )


def _inputs(model_inputs=None, n_capped=2):
    """ClosedLoopInputs stand-in（闭环只消费这些字段）。"""
    horizon = 48
    if model_inputs is None:
        model_inputs = [
            SimpleNamespace(
                source_ids=["coal_chp"],
                zone_ids=["0", "1"],
                T_ambient=[0.0] * horizon,
                solar_irradiance=[0.0] * horizon,
                demand=[[1000.0, 800.0]] * horizon,
            )
            for _ in range(n_capped)
        ]
    return SimpleNamespace(
        config=None,
        model_inputs=model_inputs,
        zone_ids=["0", "1"],
        storage_ids=[],
        weather_profile=None,
        n_steps_capped=n_capped,
        horizon=horizon,
        t_min=18.0,
        t_max=22.0,
    )


def _controller(dispatch_mw: float = 1000.0, status: str = "optimal"):
    class _Controller:
        def step(self, state, t, model_input=None, weather=None):
            return MPCStepResult(
                dispatch={"coal_chp": {"0": dispatch_mw, "1": 0.0}},
                T_indoor_pred=[999.0, 999.0],   # 不应出现在结果里（P0-2）
                soc_pred=[0.0],
                status=status,
            )

    return _Controller()


def test_closed_loop_aggregates_zones_without_unit_conversion():
    """ControlCommand.source_setpoints = Σ_zone dispatch（MW→MW 直接，P0-1 修正版）。"""
    backend = FakeBackend(Observation(timestep=0, zone_indoor_temps={"0": 20.0, "1": 19.0}))
    result = asyncio.run(
        run_mpc_closed_loop(
            _controller(dispatch_mw=1000.0),
            backend,
            city="西安",
            scenario_id="xian-001",
            initial_state=MPCState(
                T_indoor=[20.0, 20.0], soc=[], T_out_recent=[0.0] * 72
            ),
            inputs=_inputs(),
        )
    )
    assert len(backend.commands) == 2
    # dispatch zone0=1000 + zone1=0 → 聚合 1000.0 MW（无换算；2026-08-05 实证 LP 域 MW）
    assert backend.commands[0].source_setpoints == {"coal_chp": 1000.0}
    assert backend.init_calls == [("西安", "xian-001")]


def test_closed_loop_uses_observations_not_1r1c_prediction():
    """indoor_observed 来自观测；T_indoor_pred=999 必须被忽略（评审 P0-2）。"""
    backend = FakeBackend(Observation(timestep=0, zone_indoor_temps={"0": 20.0, "1": 19.0}))
    result = asyncio.run(
        run_mpc_closed_loop(
            _controller(),
            backend,
            city="西安",
            scenario_id="xian-001",
            initial_state=MPCState(
                T_indoor=[20.0, 20.0], soc=[], T_out_recent=[0.0] * 72
            ),
            inputs=_inputs(),
        )
    )
    assert result.indoor_observed[0] == {"0": 20.0, "1": 19.0}
    assert result.indoor_observed[1] == {"0": 21.0, "1": 20.0}
    # 初始状态来自 warm-up Observation
    assert result.indoor_observed[0]["0"] == 20.0


def test_closed_loop_raises_on_fallback_status():
    """LP 非 optimal（fallback）→ 显式报错，不静默（评审 P0-3）。"""
    backend = FakeBackend(Observation(timestep=0, zone_indoor_temps={"0": 20.0, "1": 19.0}))
    with pytest.raises(RuntimeError, match="非 optimal"):
        asyncio.run(
            run_mpc_closed_loop(
                _controller(status="fallback"),
                backend,
                city="西安",
                scenario_id="xian-001",
                initial_state=MPCState(
                    T_indoor=[20.0, 20.0], soc=[], T_out_recent=[0.0] * 72
                ),
                inputs=_inputs(),
            )
        )


def test_closed_loop_caps_steps_to_model_inputs():
    """n_steps_capped 封顶：model_inputs 1 个 → 只跑 1 步（评审 P1-4）。"""
    backend = FakeBackend(Observation(timestep=0, zone_indoor_temps={"0": 20.0, "1": 19.0}))
    result = asyncio.run(
        run_mpc_closed_loop(
            _controller(),
            backend,
            city="西安",
            scenario_id="xian-001",
            initial_state=MPCState(
                T_indoor=[20.0, 20.0], soc=[], T_out_recent=[0.0] * 72
            ),
            inputs=_inputs(n_capped=1),
        )
    )
    assert len(backend.commands) == 1
    assert len(result.trajectory) == 1
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/test_orchestration/test_closed_loop.py -v`
Expected: 4 个 FAIL（`ModuleNotFoundError: No module named 'thermanexus.orchestration.mpc_closed_loop'`）

- [ ] **Step 3: 实现**（创建 `thermanexus/orchestration/mpc_closed_loop.py`）

```python
"""orchestration.mpc_closed_loop — MPC ↔ 外部仿真器闭环（零 HTTP）。

职责（spec §3/§6）：滚动时域闭环——MPC 出 dispatch，ControlCommand 下发
仿真器，Observation 回喂 MPCState（替换 control/ 内部 1R1C 推进）。

评审修复：
- P0-1：ControlCommand.source_setpoints 做 zone 聚合 + kW→MW 换算
- P0-2：indoor 观测来自 Observation（不信任损坏的 1R1C 预测）
- P0-3：MPC step LP 非 optimal（fallback）→ 显式报错，不静默
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from contracts import ControlCommand, Observation, WeatherProfile
from thermanexus.control.mpc import MPCState


class SimulatorBackend(Protocol):
    """仿真器 HTTP 适配器接口（api/ 实现，orchestration 只依赖协议）。"""

    async def init(
        self,
        *,
        city: str,
        scenario_id: str,
        weather_profile: WeatherProfile,
    ) -> Observation: ...

    async def step(self, command: ControlCommand) -> Observation: ...


@dataclass
class ClosedLoopResult:
    """闭环结果：MPC 轨迹 + 每步物理观测。"""

    trajectory: list[Any]                      # MPCStepResult 列表
    indoor_observed: list[dict[str, float]]    # 每步 zone → 室内温度（2R1C 观测）
    soc_observed: list[dict[str, float]]       # 每步 storage → soc（观测）


async def run_mpc_closed_loop(
    controller: Any,
    backend: SimulatorBackend,
    *,
    city: str,
    scenario_id: str,
    initial_state: MPCState,
    inputs: Any,  # ClosedLoopInputs（duck-typed，避免循环 import）
) -> ClosedLoopResult:
    """滚动时域 MPC 闭环（观测回喂替换 1R1C 推进）。

    Parameters
    ----------
    controller : MPCController
        出 dispatch 的控制器（step 接口 duck-typed）。
    backend : SimulatorBackend
        仿真器（api/ ThermasimBackend 或测试 fake）。
    city : str
        城市名（thermasim 新主路径 composer 产出）。
    scenario_id : str
        场景 id（derived 子目录名）。
    initial_state : MPCState
        初始状态（T_indoor 会被 warm-up Observation 覆盖）。
    inputs : ClosedLoopInputs
        装配输入（同源气象、model_inputs 切片、zone/storage ids、封顶步数）。

    Returns
    -------
    ClosedLoopResult
        MPC 轨迹 + 每步观测。

    Raises
    ------
    RuntimeError
        任一步 MPC LP 非 optimal（fallback）——不静默（评审 P0-3）。
    """
    zone_ids = inputs.zone_ids
    storage_ids = inputs.storage_ids
    n_steps = inputs.n_steps_capped
    horizon = inputs.horizon

    # 初始状态：warm-up（72h）Observation 回喂真实热惯性（spec §6 决策 1）
    init_obs = await backend.init(
        city=city, scenario_id=scenario_id, weather_profile=inputs.weather_profile,
    )
    current = MPCState(
        T_indoor=[
            float(init_obs.zone_indoor_temps.get(z, initial_state.T_indoor[i]))
            for i, z in enumerate(zone_ids)
        ],
        soc=[
            float(init_obs.storage_soc.get(s, v))
            for s, v in zip(storage_ids, initial_state.soc, strict=True)
        ],
        T_out_recent=initial_state.T_out_recent,
    )

    trajectory: list[Any] = []
    indoor_observed: list[dict[str, float]] = []
    soc_observed: list[dict[str, float]] = []
    for t in range(n_steps):
        result = controller.step(
            current,
            t,
            model_input=inputs.model_inputs[t],
            weather=list(inputs.model_inputs[t].T_ambient[:horizon]),
        )

        # 评审 P0-3：LP 非 optimal 显式报错，不静默 fallback
        if result.status != "optimal":
            raise RuntimeError(
                f"MPC step {t} LP 非 optimal（status={result.status}）——"
                "不静默 fallback（spec §4.3）；请检查容量/单位（评审 P0-3）"
            )

        # 评审 P0-1 修正版（2026-08-05 实证 LP 域 = MW）：zone 聚合，
        # MW → MW 直接下发，**无换算**（初版 /1000 为 1000× 欠供，已撤销）
        command = ControlCommand(
            timestep=t,
            source_setpoints={
                src: sum(result.dispatch.get(src, {}).values())
                for src in inputs.model_inputs[t].source_ids
            },
        )
        obs = await backend.step(command)

        indoor = {
            z: float(obs.zone_indoor_temps[z])
            for z in zone_ids
            if z in obs.zone_indoor_temps
        }
        indoor_observed.append(indoor)
        soc = {
            s: float(obs.storage_soc[s])
            for s in storage_ids
            if s in obs.storage_soc
        }
        soc_observed.append(soc)
        trajectory.append(result)

        # 观测回喂 MPCState（替换 1R1C _update_building_state 推进）
        current = MPCState(
            T_indoor=[
                indoor.get(z, current.T_indoor[i])
                for i, z in enumerate(zone_ids)
            ],
            soc=[
                soc.get(s, v)
                for s, v in zip(storage_ids, current.soc, strict=True)
            ],
            T_out_recent=current.T_out_recent,
        )

    return ClosedLoopResult(
        trajectory=trajectory,
        indoor_observed=indoor_observed,
        soc_observed=soc_observed,
    )
```

- [ ] **Step 4: 运行确认通过**

Run: `uv run pytest tests/test_orchestration/test_closed_loop.py -v`
Expected: 4 个 PASS

- [ ] **Step 5: Commit**

```bash
git add thermanexus/orchestration/mpc_closed_loop.py tests/test_orchestration/test_closed_loop.py
git commit -m "feat(orchestration): MPC 闭环循环——dispatch→ControlCommand→Observation 回喂
kW→MW 换算、观测替代 1R1C 预测、LP 非 optimal 显式报错（评审 P0-1/2/3）"
```

---

### Task 5: ThermasimBackend HTTP 适配器

**Files:**
- Modify: `thermanexus/api/thermasim_client.py`
- Create: `tests/test_thermasim_client.py`

- [ ] **Step 1: 写失败测试**（`tests/test_thermasim_client.py`）

```python
"""thermasim_client — ThermasimBackend 契约测试（MockTransport，零真实服务）。"""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from contracts import ControlCommand, Observation, WeatherProfile
from thermanexus.api.thermasim_client import (
    ThermasimBackend,
    ThermasimUnavailableError,
)


def _profile() -> WeatherProfile:
    return WeatherProfile(
        timesteps=[0, 1],
        TAmbient=[0.0, 1.0],
        GHI=[0.0, 0.0],
        wind_speed=[1.0, 1.0],
    )


def test_backend_init_sends_city_main_path() -> None:
    """init 请求体必须含 city（评审 P2-6）——否则静默走退化旧路径。"""
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        captured["json"] = body
        assert request.url.path == "/simulate/init"
        return httpx.Response(
            200,
            json={
                "timestep": 0,
                "nodeTemperatures": {},
                "pipeFlows": {},
                "storageSoc": {},
                "zoneIndoorTemps": {"0": 20.0},
                "noiseFlags": {},
            },
        )

    backend = ThermasimBackend(
        base_url="http://sim", transport=httpx.MockTransport(handler)
    )
    result = asyncio.run(
        backend.init(city="西安", scenario_id="xian-001", weather_profile=_profile())
    )
    assert captured["json"]["city"] == "西安"
    assert captured["json"]["scenario_id"] == "xian-001"
    assert captured["json"]["dt_min"] == 60
    assert isinstance(result, Observation)
    assert result.zone_indoor_temps == {"0": 20.0}


def test_backend_step_round_trip() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["sourceSetpoints"] == {"coal_chp": 1.5}
        return httpx.Response(
            200,
            json={
                "timestep": 3,
                "nodeTemperatures": {},
                "pipeFlows": {},
                "storageSoc": {"tank_a": 0.4},
                "zoneIndoorTemps": {"0": 20.5},
                "noiseFlags": {},
            },
        )

    backend = ThermasimBackend(
        base_url="http://sim", transport=httpx.MockTransport(handler)
    )
    result = asyncio.run(
        backend.step(ControlCommand(timestep=3, source_setpoints={"coal_chp": 1.5}))
    )
    assert result.zone_indoor_temps == {"0": 20.5}
    assert result.storage_soc == {"tank_a": 0.4}


def test_backend_raises_unavailable_on_connection_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    backend = ThermasimBackend(
        base_url="http://sim", transport=httpx.MockTransport(handler)
    )
    with pytest.raises(ThermasimUnavailableError):
        asyncio.run(
            backend.init(city="西安", scenario_id="xian-001", weather_profile=_profile())
        )
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/test_thermasim_client.py -v`
Expected: 3 个 FAIL（`ImportError: cannot import name 'ThermasimBackend'`）

- [ ] **Step 3: 实现**（`thermanexus/api/thermasim_client.py` 追加，保留既有函数）

在文件末尾追加（import 已有 httpx/cast；补 `from contracts import Observation` 到顶部 imports）：

```python
class ThermasimUnavailableError(RuntimeError):
    """ThermaSim 服务不可达或契约错误（api 层映射 503，不做回退）。"""


class ThermasimBackend:
    """``SimulatorBackend`` 的 HTTP 实现（唯一碰 httpx 处，spec §6）。

    - ``init`` 走新主路径：body 含 ``city``（composer 产出）+ ``scenario_id``
      （derived 子目录）——旧路径（仅 scenario_id）会静默退化为退化 SimSpec
    - 失败抛 ``ThermasimUnavailableError``（不静默，调用方决定 503）
    """

    def __init__(
        self,
        base_url: str = THERMASIM_BASE,
        dt_min: int = 60,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url
        self._dt_min = dt_min
        self._transport = transport

    async def init(
        self,
        *,
        city: str,
        scenario_id: str,
        weather_profile: WeatherProfile,
    ) -> Observation:
        try:
            async with httpx.AsyncClient(
                timeout=30.0, transport=self._transport
            ) as client:
                resp = await client.post(
                    f"{self._base_url}/simulate/init",
                    json={
                        "city": city,
                        "scenario_id": scenario_id,
                        "weather": weather_profile.model_dump(by_alias=True),
                        "dt_min": self._dt_min,
                    },
                )
                resp.raise_for_status()
                return Observation.model_validate(resp.json())
        except (httpx.HTTPError, ValueError) as exc:
            raise ThermasimUnavailableError(
                f"ThermaSim /simulate/init 失败: {exc}"
            ) from exc

    async def step(self, command: ControlCommand) -> Observation:
        try:
            async with httpx.AsyncClient(
                timeout=10.0, transport=self._transport
            ) as client:
                resp = await client.post(
                    f"{self._base_url}/simulate/step",
                    json=command.model_dump(by_alias=True),
                )
                resp.raise_for_status()
                return Observation.model_validate(resp.json())
        except (httpx.HTTPError, ValueError) as exc:
            raise ThermasimUnavailableError(
                f"ThermaSim /simulate/step 失败: {exc}"
            ) from exc
```

（`httpx.AsyncBaseTransport` 类型注解需要 `from typing import TYPE_CHECKING` 保护？不需要——httpx 已 import，`AsyncBaseTransport` 是 httpx 公开类型。）

- [ ] **Step 4: 运行确认通过**

Run: `uv run pytest tests/test_thermasim_client.py -v`
Expected: 3 个 PASS

- [ ] **Step 5: Commit**

```bash
git add thermanexus/api/thermasim_client.py tests/test_thermasim_client.py
git commit -m "feat(api): ThermasimBackend——init 走 city 新主路径 + 契约测试
失败抛 ThermasimUnavailableError（映射 503，不静默回退）"
```

---

### Task 6: API 接线（schemas + routes/mpc.py）

**Files:**
- Modify: `thermanexus/api/schemas.py:240-244`（MPCRequest）、`thermanexus/api/routes/mpc.py`
- Modify: `tests/test_api_mpc.py`（追加 `TestMPCThermasimMode`）

- [ ] **Step 1: 写失败测试**（`tests/test_api_mpc.py` 追加）

```python
class TestMPCThermasimMode:
    """POST /mpc/run simulation=thermasim 契约测试（mock 管线）。"""

    def test_thermasim_mode_mock_pipeline(self, client_with_scenario):
        with patch(
            "thermanexus.api.routes.mpc._run_mpc_thermasim_pipeline",
            return_value=MOCK_MPC_RESULT,
        ):
            resp = client_with_scenario.post(
                "/mpc/run",
                json={
                    "scenario_id": "test-001",
                    "n_steps": 2,
                    "mode": "lp",
                    "simulation": "thermasim",
                },
            )
        assert resp.status_code == 200
        assert resp.json()["scenario_id"] == "test-001"

    def test_thermasim_unavailable_503(self, client_with_scenario):
        from thermanexus.api.thermasim_client import ThermasimUnavailableError

        with patch(
            "thermanexus.api.routes.mpc._run_mpc_thermasim_pipeline",
            side_effect=ThermasimUnavailableError("service down"),
        ):
            resp = client_with_scenario.post(
                "/mpc/run",
                json={
                    "scenario_id": "test-001",
                    "n_steps": 2,
                    "mode": "lp",
                    "simulation": "thermasim",
                },
            )
        assert resp.status_code == 503
        assert "service down" in resp.json()["detail"]

    def test_thermasim_missing_results_404(self, client_with_scenario):
        with patch(
            "thermanexus.api.routes.mpc._run_mpc_thermasim_pipeline",
            side_effect=FileNotFoundError("缺少 LP 投资解"),
        ):
            resp = client_with_scenario.post(
                "/mpc/run",
                json={
                    "scenario_id": "test-001",
                    "n_steps": 2,
                    "mode": "lp",
                    "simulation": "thermasim",
                },
            )
        assert resp.status_code == 404

    def test_thermasim_lp_fallback_500(self, client_with_scenario):
        with patch(
            "thermanexus.api.routes.mpc._run_mpc_thermasim_pipeline",
            side_effect=RuntimeError("MPC step 0 LP 非 optimal"),
        ):
            resp = client_with_scenario.post(
                "/mpc/run",
                json={
                    "scenario_id": "test-001",
                    "n_steps": 2,
                    "mode": "lp",
                    "simulation": "thermasim",
                },
            )
        assert resp.status_code == 500
        assert "非 optimal" in resp.json()["detail"]
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/test_api_mpc.py -v -k ThermasimMode`
Expected: 4 个 FAIL（`_run_mpc_thermasim_pipeline` 不存在 / simulation 字段被忽略返回 200 或 422）

- [ ] **Step 3: 实现**

`thermanexus/api/schemas.py:240-244`：

```python
class MPCRequest(BaseModel):
    """Request body for POST /mpc/run."""
    scenario_id: str
    n_steps: int = 168
    mode: Literal["lp", "nn"] = "lp"
    simulation: Literal["internal", "thermasim"] = "internal"
```

`thermanexus/api/routes/mpc.py`：在 `_run_mpc_pipeline` 之后追加：

```python
async def _run_mpc_thermasim_pipeline(
    scenario_id: str,
    n_steps: int,
    mode: str,
) -> dict[str, Any]:
    """Run MPC closed-loop against ThermaSim（orchestration 驱动，不做回退）。

    thermasim 不可达/契约错误 → ``ThermasimUnavailableError``（→ 503）；
    MPC LP 非 optimal → ``RuntimeError``（→ 500）；缺 LP 结果 → 404。
    """
    from thermanexus.api.routes._paths import scenario_path
    from thermanexus.api.thermasim_client import ThermasimBackend
    from thermanexus.control.mpc import MPCController, MPCState
    from thermanexus.orchestration.assemble import (
        assemble_closed_loop_inputs,
        ensure_derived,
    )
    from thermanexus.orchestration.mpc_closed_loop import run_mpc_closed_loop

    path = scenario_path(scenario_id)
    if not path.exists():
        raise HTTPException(
            status_code=404, detail=f"Scenario '{scenario_id}' not found"
        )

    from contracts import ScenarioModel

    scenario = ScenarioModel.model_validate(
        json.loads(path.read_text(encoding="utf-8"))
    )
    # 懒物化 derived（缺失 → LP 结果 + scenario → 四 JSON）
    # 评审 Important-2（2026-08-05 追加）：/optimize 不落盘、export_investment_result
    # 零调用者——干净环境无 results → 现场求解投资 LP + 落盘，再物化。
    try:
        ensure_derived(scenario, path.parent)
    except FileNotFoundError:
        from thermanexus.analysis.export import export_investment_result
        from thermanexus.api.routes.optimize import run_full_optimize_pipeline

        results_dir = path.parent / "results"
        opt_result = run_full_optimize_pipeline(scenario_id, scenario_path=path)
        export_investment_result(scenario_id, opt_result, results_dir)
        ensure_derived(scenario, path.parent)

    # 同源气象装配（load_weather → demand → ModelInput 切片 + WeatherProfile）
    inputs = assemble_closed_loop_inputs(scenario_id, n_steps)

    # NN 模型路径与 internal 分支一致（env 构造）
    forecast_model_path = (
        os.environ.get("THERMANEXUS_MODEL_DIR", "./models/")
    ) + "load_forecast.onnx" if mode == "nn" else None
    policy_model_path = (
        os.environ.get("THERMANEXUS_MODEL_DIR", "./models/")
    ) + "mpc_policy.onnx" if mode == "nn" else None

    controller = MPCController(
        config=inputs.config,
        mode=mode,  # type: ignore[arg-type]
        forecast_model_path=forecast_model_path,
        policy_model_path=policy_model_path,
    )
    initial_state = MPCState(
        T_indoor=[0.5 * (inputs.t_min + inputs.t_max)] * len(inputs.zone_ids),
        soc=[0.0] * len(inputs.storage_ids),
        T_out_recent=(
            list(inputs.model_inputs[0].T_ambient[:72])
            if inputs.model_inputs
            else [5.0] * 72
        ),
    )
    # T_out_recent 首元素用 T_ambient 第 0 小时（= 仿真天气 idx 72）
    if inputs.model_inputs:
        initial_state.T_out_recent[-1] = float(inputs.model_inputs[0].T_ambient[0])

    result = await run_mpc_closed_loop(
        controller,
        ThermasimBackend(),
        city=scenario.meta.name,
        scenario_id=scenario_id,
        initial_state=initial_state,
        inputs=inputs,
    )

    # 序列化：indoor_temp 用 2R1C 观测（评审 P0-2，不信任 T_indoor_pred）
    timesteps = [
        MPCTimestep(
            t=t,
            executed=step_result.dispatch,
            indoor_temp=indoor,
        )
        for t, (step_result, indoor) in enumerate(
            zip(result.trajectory, result.indoor_observed, strict=True)
        )
    ]
    total_violations = sum(
        1
        for indoor in result.indoor_observed
        for v in indoor.values()
        if v < inputs.t_min or v > inputs.t_max
    )
    return {
        "scenario_id": scenario_id,
        "mode": mode,
        "timesteps": [ts.model_dump(mode="json") for ts in timesteps],
        "metrics": {
            "total_cost_cny": 0.0,
            "total_emission_tco2": 0.0,
            "comfort_violation_count": total_violations,
            "regret_pct": 0.0,
        },
    }
```

`mpc_run`（`:212-251`）改造成两分支 + 异常映射：

```python
@router.post("/mpc/run", response_model=MPCLog)
async def mpc_run(req: MPCRequest, request: Request) -> MPCLog:
    """Run MPC closed-loop simulation.

    ``mode="lp"`` uses the LP controller (<0.5 s/step, always correct).
    ``mode="nn"`` uses ONNX-accelerated neural controller (<15 ms/step, faster).

    ``simulation="internal"``（默认）进程内 1R1C 闭环；
    ``simulation="thermasim"`` 驱动 ThermaSim 2R1C 高保真闭环（不可达 → 503）。

    NN mode requires pre-initialised ONNX sessions on ``request.app.state``.
    """
    if req.mode == "nn":
        fs = getattr(request.app.state, "forecast_session", None)
        ps = getattr(request.app.state, "policy_session", None)
        if fs is None or ps is None:
            raise HTTPException(
                status_code=400,
                detail="NN mode requested but ONNX models are not loaded. "
                       "Place models/load_forecast.onnx and models/mpc_policy.onnx "
                       "in the model directory, or use mode='lp'.",
            )

    try:
        if req.simulation == "thermasim":
            result = await _run_mpc_thermasim_pipeline(
                req.scenario_id, req.n_steps, req.mode,
            )
        else:
            result = _run_mpc_pipeline(
                req.scenario_id, req.n_steps, req.mode,
            )
    except HTTPException:
        raise
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ThermasimUnavailableError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"MPC simulation failed: {str(e)}",
        ) from e

    return MPCLog(
        scenario_id=result["scenario_id"],
        mode=result["mode"],
        timesteps=[MPCTimestep(**ts) for ts in result["timesteps"]],
        metrics=MPCMetrics(**result["metrics"]),
    )
```

（`ThermasimUnavailableError` 顶部 import：`from thermanexus.api.thermasim_client import ThermasimUnavailableError`——延迟 import 放 `_run_mpc_thermasim_pipeline` 内则异常映射处也要可见；直接在模块顶部 import 该异常类（轻量，httpx 已装）。注意模块顶部 import 需放 `mpc_run` 引用的位置——直接加在文件顶部 imports。）

- [ ] **Step 4: 运行确认通过**

Run: `uv run pytest tests/test_api_mpc.py -v`
Expected: 全 PASS（原有 10 个 + 新增 4 个）

- [ ] **Step 5: Commit**

```bash
git add thermanexus/api/schemas.py thermanexus/api/routes/mpc.py tests/test_api_mpc.py
git commit -m "feat(api): /mpc/run simulation=thermasim 模式——orchestration 驱动
503/404/500 显式映射（不做回退）；MPCRequest.simulation 默认 internal 保兼容"
```

---

### Task 7: 导出与文档

**Files:**
- Create: `thermanexus/orchestration/__init__.py`
- Modify: `CLAUDE.md`（依赖图 + 架构段）、`thermanexus/api/CLAUDE.md`（模块清单）

- [ ] **Step 1: 创建 `__init__.py`**

```python
"""orchestration — MPC 闭环编排（装配 + 闭环驱动）。

依赖 data/ + forge/ + control/ + contracts；零 HTTP（SimulatorBackend 由
api/ 注入闭环循环）。spec：docs/superpowers/specs/2026-08-04-mpc-thermasim-closed-loop-design.md
"""

from thermanexus.orchestration.assemble import (
    ClosedLoopInputs,
    assemble_closed_loop_inputs,
    ensure_derived,
    load_techno_economic,
    materialize_derived,
    shifted_weather_profile,
)
from thermanexus.orchestration.mpc_closed_loop import (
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

- [ ] **Step 2: 验证导入 + 全量相关测试**

Run: `uv run python -c "from thermanexus.orchestration import run_mpc_closed_loop, materialize_derived; print('ok')"`
Expected: `ok`

Run: `uv run pytest tests/test_orchestration/ tests/test_thermasim_client.py tests/test_api_mpc.py tests/test_mpc.py tests/test_api/test_validate.py -v`
Expected: 全 PASS

- [ ] **Step 3: 更新 CLAUDE.md 依赖图**

在 Python 包依赖图 `control/` 与 `api/` 之间插入：

```
  ├── orchestration/ ← depends on data/ + forge/ + control/（闭环编排：
  │      同源气象装配 + derived 物化 + MPC↔thermasim 闭环；零 HTTP，
  │      SimulatorBackend 由 api/ 注入）
  ├── api/       ← depends on thermanexus/（含 orchestration/，thin HTTP wrapper）
```

并在 `api/` 说明后补充一行：`orchestration/` 与 `api/` 关系：api 提供 ThermasimBackend（HTTP），orchestration 定义闭环循环（协议注入）。

- [ ] **Step 4: 更新 thermanexus/api/CLAUDE.md 模块清单**

模块清单追加：

```
| `routes/mpc.py` | POST `/mpc/run`——MPC 闭环仿真（`simulation: internal|thermasim`） | ✅ Sprint 4 + 2026-08-04 |
```

并在外部依赖清单追加：

| `ThermasimBackend`, `ThermasimUnavailableError` | `thermanexus.api.thermasim_client` | thermasim HTTP 适配器——routes/mpc.py（thermasim 模式） |
| `run_mpc_closed_loop`, `assemble_closed_loop_inputs` | `thermanexus.orchestration` | MPC↔thermasim 闭环编排——routes/mpc.py |

- [ ] **Step 5: 单位文档核查（2026-08-05 修正版——不改动）**

2026-08-05 实证 LP 域 = MW（spec §4）：`data/pipeline.py:171-176` 注释（demand_dict kW → ModelInput MW）与 `analysis/export.py` docstring（capacities MW）**均正确，不改动**（先前版本基于错误的"kW 域"前提，已撤销）。`_update_building_state` 6574°C 根因在 control/ 内部（kW 当 MW 喂入），留 spec §4 范围说明中的 TODO。

- [ ] **Step 6: ruff + mypy + Commit**

Run: `uv run ruff check thermanexus/orchestration/ thermanexus/api/thermasim_client.py thermanexus/api/routes/mpc.py thermanexus/control/mpc.py`
Expected: 0 告警

Run: `uv run mypy --strict thermanexus/orchestration/ thermanexus/api/thermasim_client.py thermanexus/api/routes/mpc.py`
Expected: 0 错误

```bash
git add thermanexus/orchestration/__init__.py CLAUDE.md thermanexus/api/CLAUDE.md
git commit -m "chore(docs): orchestration 导出 + CLAUDE.md 依赖图/api 模块清单更新"
```

---

### Task 8: E2E 验证（手动，答辩数据来源）

**Files:**
- 无代码改动——运行验证

- [ ] **Step 1: 起 thermasim 真服务**

Run（后台）：`uv run uvicorn thermasim.api.server:app --port 8001`
Expected: `Uvicorn running on http://127.0.0.1:8001`；`curl localhost:8001/health` → `{"status":"ok"}`

- [ ] **Step 2: 起 thermanexus API**

Run（后台）：`uv run uvicorn thermanexus.api.main:app --port 8000`
Expected: `Uvicorn running on http://127.0.0.1:8000`

- [ ] **Step 3: 触发 thermasim 闭环**

Run:

```bash
curl -s -X POST localhost:8000/mpc/run \
  -H 'Content-Type: application/json' \
  -d '{"scenario_id": "xian-001", "n_steps": 24, "mode": "lp", "simulation": "thermasim"}' \
  | python3 -m json.tool > /tmp/mpc_thermasim_e2e.json
```

Expected: 200；`data/derived/xian-001/sources.json` 等四文件已生成（懒物化）

- [ ] **Step 4: 断言结果合理**

```bash
python3 - <<'EOF'
import json
d = json.load(open('/tmp/mpc_thermasim_e2e.json'))
assert len(d['timesteps']) == 24, len(d['timesteps'])
temps = [v for ts in d['timesteps'] for v in ts['indoor_temp'].values()]
print('indoor range:', min(temps), '..', max(temps))
# 物理合理性：2R1C 供暖仿真室温应在舒适带附近（[-5, 40] 粗查；细查 18-22 附近）
assert all(-5.0 <= t <= 40.0 for t in temps), temps
assert d['metrics']['comfort_violation_count'] >= 0
print('OK: 24 steps, temps in range')
EOF
```

Expected: `OK: 24 steps, temps in range`；indoor range 应为 2R1C 物理量级（贴近 18-22°C 附近波动，而非 6574°C）

- [ ] **Step 5: 记录答辩数据（P2 答辩排练输入）**

Run: `python3 -c "import json; d=json.load(open('/tmp/mpc_thermasim_e2e.json')); print('violations:', d['metrics']['comfort_violation_count'])"`

将 E2E 输出（indoor range、violation count、executed dispatch 样例）记录到项目答辩材料（如 `docs/demo/` 或 HANDOFF §2），作为"MPC 在高保真模型上的鲁棒性验证"证据。

---

## Self-Review 备注

- **Spec 覆盖**：§2 目标 1-5 → Task 1（单位）+ Task 2（derived）+ Task 3（气象）+ Task 4（闭环）+ Task 6（API）+ Task 8（E2E）；§4 六项修复 → Task 1/3/4；§5 物化 → Task 2；§6 闭环决策 → Task 4；§7 契约 → Task 6；§8 测试策略 → 各 Task 测试；§10 关联文件 → 全覆盖；§11 非目标 → 未做（正确排除）
- **已知边界**：`_update_building_state` 根因修复（internal 模式 6574°C）不在本计划（spec §11 TODO，答辩前 P2 处理）；`_load_techno_economic` 既有 6 处路由重复不重构（范围外，orchestration 自带一份）

## E2E 实测记录（2026-08-05，终审 Important-1 补记）

**链路验证 ✅**：`/mpc/run simulation=thermasim` xian-001 n_steps=24 → HTTP 200，65.9s；24 timesteps；6 源 dispatch（coal/gas/ashp/solar/biomass/eb）；coal zone0=1081.5 MW（MW 域正确，与投资解装机 2773.6 MW 同量级）；懒物化四 JSON 已生成；观测回喂生效（indoor_temp 来自 2R1C）。

**数值发现 ⚠️（thermasim 模型问题，非本分支代码缺陷）**：indoor range **32.7–55.6°C**、violation 312/312（Step 4 的 [-5,40] 断言不满足）。已隔离根因：**warm-up 72h 零供热自由运行后初始室温即 33.9–54.1°C**（直接调 /simulate/init 复现）——2R1C 建筑模型在无供热下被加热至 40+°C，指向 thermasim 内部参数（internal gains / 热容 / 太阳得热 / 散热器路径）标定问题。MPC 调度本身单位/量级正确（dispatch MW 与需求同域）。

**顺带修复（E2E 阻塞项）**：
1. `thermasim/data/composer_bridge.py` zone_id int→str（gpkg OPTICS 标签 int 0-12 vs BuildingSpec 契约 str → assemble_sim_spec 500；/validate 与 MPC 闭环从未跑通的根因之一）——commit 559277b
2. pyproject `dependency-groups.thermasim` 缺 geopandas（pyogrio.read_dataframe 运行时需要；E2E 环境补装，**pyproject 修正留 TODO**）

**跟进项（P2 答辩前）**：thermasim 2R1C 模型校准（warm-up 过热根因）；`MPCTimestep.soc` 扁平化接线（soc_observed 已收集未消费，需 TS 同步）；pyproject thermasim group 补 geopandas；`_paths` 依赖方向上移中性模块。
