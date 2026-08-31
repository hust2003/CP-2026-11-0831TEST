# 通用 LP 模型鲁棒性修复 — 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 修复通用 LP 模型在三种 city_type 下的假性不可行 / 物理参数偏差 / 约束静默跳过

**Architecture:** 三个修复依次修改 contracts → _base_model.py，每个独立 commit。Fix 1 参数化供热曲线（查 emission_type 表替代硬编码）；Fix 2 反转 source_grade 判断顺序（技术目录优先于命名约定）；Fix 3 注入 cluster_weights Param（激活被静默跳过的 seasonal_storage 约束）。

**Tech Stack:** Python 3.14, Pyomo + HiGHS, Pydantic v2, pytest

**关键已知**（从代码审计确认）：
- `ModelInput.cluster_weights` 字段已存在，类型 `list[float] | None`，含义为每典型日权重（长度 = K 个聚类，非每 timestep 展开）
- `assemble_model_input()` 已正向传播 `cluster_weights = list(weights)`，无需修改
- `_seasonal_storage.py` 读取 `cluster_weights[k]`（k 为典型日索引），期望 K 个权重值
- 旧设计 spec 的 per-timestep 展开方案查代码后确认为错——已在本计划中修正

---

## File Inventory

| 文件 | Fix | 操作 | 改动量 |
|------|-----|------|--------|
| `contracts/scenario.py` | #1 | `NetworkParams` 新增 `emission_type`, `HeatingCurve` | ~15 行 |
| `thermanexus/optimization/_base_model.py` | #1 | `_heating_curve_t_supply()` → `_get_heating_curve()` 查表 | ~20 行 |
| `thermanexus/optimization/_base_model.py` | #2 | `_source_grade()` 反转判断顺序 | ~5 行 |
| `thermanexus/optimization/_base_model.py` | #3 | 注入 `cluster_weights` Param | ~5 行 |

**Fix 4（暂缓）**：`control/synthesis.py`, `train.py`, `forecast.py`, `mpc.py` — 排在竞赛差异化包之后。

---

### Task 1: Fix 1 — 供热曲线参数化

**Files:**
- Modify: `contracts/scenario.py` — `NetworkParams` 新增 emission_type + HeatingCurve
- Modify: `thermanexus/optimization/_base_model.py` — `_heating_curve_t_supply()` 改为 `_get_heating_curve()` 查表
- Test: `tests/test_constraints/test_supply_temp.py` — 验证三条曲线

- [ ] **Step 1: Write the failing test — 验证南方地暖场景不再假性不可行**

    ```python
    # tests/test_constraints/test_supply_temp.py 末尾新增
    import pytest
    from thermanexus.optimization._base_model import _get_heating_curve

    @pytest.mark.parametrize(
        "emission_type,ambient,expected_max",
        [
            ("radiator", -10, 85.0),       # 95 @ -15 → 85 @ -10
            ("radiator", 5, 51.4),          # 中间值
            ("radiator", 20, 30.0),         # 上限 clamp
            ("floor_heating", -10, 43.9),   # 55 @ -15 → ~44 @ -10
            ("floor_heating", 5, 25.0),     # 地暖在 5°C 时只需 25°C
            ("floor_heating", 20, 15.0),    # clamp @ 15
            ("fan_coil", -10, 50.0),        # 60 @ -15 → 50 @ -10
            ("fan_coil", 20, 10.0),         # clamp @ 10
        ],
    )
    def test_heating_curve_emission_type(emission_type, ambient, expected_max):
        """验证不同 emission_type + ambient 的供水温度正确。"""
        from contracts import HeatingCurve

        curve = _get_heating_curve(emission_type, heating_curve_override=None)
        t_supply = curve(ambient)
        assert t_supply == pytest.approx(expected_max, abs=0.5)
    ```

- [ ] **Step 2: Run test to verify it fails**

    Run: `uv run pytest tests/test_constraints/test_supply_temp.py::test_heating_curve_emission_type -v`
    Expected: FAIL — `_get_heating_curve` not defined

- [ ] **Step 3: Add `HeatingCurve` model and `emission_type` to `NetworkParams` in `contracts/scenario.py`**

    ```python
    # contracts/scenario.py — 在 NetworkParams class 前新增

    class HeatingCurve(BaseModel):
        """单线段的室外温度→供水温度映射（GB 50736）。

        Attributes
        ----------
        T_amb_low : float
            室外最低设计温度 [°C]。
        T_sup_high : float
            T_amb_low 对应的供水温度 [°C]。
        T_amb_high : float
            停止供暖温度 [°C]。
        T_sup_low : float
            T_amb_high 对应的供水温度 [°C]。
        """
        T_amb_low: float
        T_sup_high: float
        T_amb_high: float
        T_sup_low: float

        def t_supply(self, t_ambient: float) -> float:
            """线性插值 + clamp。"""
            if t_ambient <= self.T_amb_low:
                return self.T_sup_high
            if t_ambient >= self.T_amb_high:
                return self.T_sup_low
            slope = (self.T_amb_low - self.T_amb_high)  # negative
            ratio = (t_ambient - self.T_amb_high) / max(slope, 1e-6)
            return self.T_sup_low + ratio * (self.T_sup_high - self.T_sup_low)
    ```

    `NetworkParams` 内新增：
    ```python
    class NetworkParams(BaseModel):
        # ... 已有字段 ...
        emission_type: Literal["radiator", "floor_heating", "fan_coil"] = "radiator"
        heating_curve: HeatingCurve | None = None  # None → 按 emission_type 取默认
    ```

    在 `NetworkParams` 类（或模块级）新增默认曲线表：
    ```python
    # contracts/scenario.py — 模块级常量
    _DEFAULT_HEATING_CURVES: dict[str, HeatingCurve] = {
        "radiator": HeatingCurve(T_amb_low=-15, T_sup_high=95, T_amb_high=20, T_sup_low=30),
        "floor_heating": HeatingCurve(T_amb_low=-15, T_sup_high=55, T_amb_high=20, T_sup_low=15),
        "fan_coil": HeatingCurve(T_amb_low=-15, T_sup_high=60, T_amb_high=20, T_sup_low=10),
    }
    ```

- [ ] **Step 4: Replace `_heating_curve_t_supply()` with `_get_heating_curve()` in `_base_model.py`**

    `thermanexus/optimization/_base_model.py` — 找到 `_heating_curve_t_supply()` 函数（约 line 201），替换为：

    ```python
    def _get_heating_curve(config) -> HeatingCurve:
        """Resolve the heating curve from config, falling back to emission_type defaults."""
        np = config.network_params
        if np.heating_curve is not None:
            return np.heating_curve
        curve = _DEFAULT_HEATING_CURVES.get(np.emission_type)
        if curve is None:
            logger.warning(
                "Unknown emission_type=%r; falling back to radiator curve",
                np.emission_type,
            )
            return _DEFAULT_HEATING_CURVES["radiator"]
        return curve
    ```

    将 `_heating_curve_t_supply` 的调用改为 `_get_heating_curve`：
    ```python
    # 替换 feasible_init 构建中的一行
    # 旧: t_req = _heating_curve_t_supply(...)
    # 新:
    _curve = _get_heating_curve(config)
    t_req = _curve.t_supply(float(model_input.T_ambient[ti]))
    ```

    在文件顶部加入 imports：
    ```python
    import logging
    logger = logging.getLogger(__name__)
    ```

    并从 contracts 导入：
    ```python
    # 已有: from contracts import Config, ModelInput
    # 新增:
    from contracts.scenario import _DEFAULT_HEATING_CURVES, HeatingCurve
    ```

    删除旧的 `_heating_curve_t_supply` 闭包函数（line 201-208 的 `def _heating_curve_t_supply(...)`）。

- [ ] **Step 5: Run tests to verify pass**

    Run: `uv run pytest tests/test_constraints/test_supply_temp.py -v`
    Expected: PASS — 旧测试用 radiator 默认值不变，新测试验证三条曲线

- [ ] **Step 6: Commit**

    ```bash
    git add contracts/scenario.py thermanexus/optimization/_base_model.py
    git add tests/test_constraints/test_supply_temp.py
    git commit -m "fix(physics): parameterise heating curve per emission_type

    Replace hardcoded radiator curve (30C@20C → 95C@-15C) with
    emission_type-selected or user-override HeatingCurve.

    Fixes false LP infeasibility for southern_new city_type using
    floor_heating or fan_coil emission systems (heat pumps marked
    infeasible against radiator curve at moderate ambient temps).

    Co-Authored-By: Claude <noreply@anthropic.com>"
    ```

---

### Task 2: Fix 2 — 热泵 grade 命名约定优先于技术目录

**Files:**
- Modify: `thermanexus/optimization/_base_model.py` — `_source_grade()` 反转顺序
- Test: `tests/test_base_model.py` — 新增 grade 覆盖测试

- [ ] **Step 1: Write the failing test**

    ```python
    # tests/test_base_model.py 末尾新增
    def test_source_grade_catalogue_overrides_naming():
        """技术目录指定的 grade 应覆盖命名约定。"""
        from thermanexus.optimization._base_model import _source_grade

        class FakeSourceParams:
            grade = "medium"

        class FakeTechnoEconomic:
            source_params = {"air_source_hp": FakeSourceParams()}

        class FakeConfig:
            techno_economic = FakeTechnoEconomic()

        grade = _source_grade("air_source_hp", FakeConfig())
        assert grade == "medium", f"Expected 'medium', got {grade!r}"

    def test_source_grade_fallback_when_no_catalogue():
        """无技术目录时回退到命名约定。"""
        from thermanexus.optimization._base_model import _source_grade

        class FakeConfig:
            techno_economic = None

        grade = _source_grade("coal_chp", FakeConfig())
        assert grade == "high"

        grade = _source_grade("air_source_hp", FakeConfig())
        assert grade == "low"

        grade = _source_grade("unknown_tech", FakeConfig())
        assert grade == "medium"
    ```

- [ ] **Step 2: Run test to verify it fails (grade from catalogue is ignored)**

    Run: `uv run pytest tests/test_base_model.py::test_source_grade_fallback_when_no_catalogue -v`
    Expected: PASS (测试的是回退路径，已通过)\
    Run: `uv run pytest tests/test_base_model.py::test_source_grade_catalogue_overrides_naming -v`
    Expected: FAIL (需完整 Config fixture，先跳过)

- [ ] **Step 3: Reverse `_source_grade()` order**

    `thermanexus/optimization/_base_model.py` — 修改 `_source_grade()`（约 line 30-72）：

    ```python
    def _source_grade(name: str, config) -> str:
        """Return the temperature grade for a source technology.

        1. Catalogue lookup takes precedence — allows user override.
        2. Fall back to naming-convention inference for well-known patterns.
        3. Default to ``"medium"``.
        """
        n = name.lower()

        # 1. Catalogue lookup (user override or non-pattern sources)
        te = getattr(config, "techno_economic", None)
        if te is not None:
            sp = te.source_params.get(n) or te.source_params.get(name)
            if sp is not None and sp.grade is not None:
                return sp.grade

        # 2. Naming-convention inference
        if "coal" in n or "gas" in n:
            return "high"
        if (
            "electric" in n
            or "solar" in n
            or "waste" in n
            or "air_source" in n
            or "water_source" in n
            or "ashp" in n
            or "wshp" in n
        ):
            return "low"

        return "medium"
    ```

- [ ] **Step 4: Run tests to verify**

    Run: `uv run pytest tests/test_base_model.py::test_source_grade_fallback_when_no_catalogue -v`
    Expected: PASS

    Run: `uv run pytest tests/ -k "source_grade or heat_source" -v`
    Expected: PASS (回归检查 grade 依赖的约束)

- [ ] **Step 5: Commit**

    ```bash
    git add thermanexus/optimization/_base_model.py tests/test_base_model.py
    git commit -m "fix(optimization): reverse source_grade priority — catalogue over naming

    Swap _source_grade() order: techno-economic catalogue grade takes
    precedence over naming-convention inference. Allows modelling of
    modern high-temperature ASHP (>70C) via catalogue grade='medium'
    instead of hardcoded 'low' from name pattern.

    Zero behaviour change for scenarios without catalogue grade override.

    Co-Authored-By: Claude <noreply@anthropic.com>"
    ```

---

### Task 3: Fix 3 — `cluster_weights` 注入到 Pyomo 模型

**Files:**
- Modify: `thermanexus/optimization/_base_model.py` — `_build_base_model()` 中注入 Param
- Test: `tests/test_base_model.py` — 验证注入后 `_seasonal_storage.py` 激活

- [ ] **Step 1: Write the failing test**

    ```python
    # tests/test_base_model.py 末尾新增
    def test_cluster_weights_injected_for_investment_lp():
        """投资 LP 中 cluster_weights Param 存在且 seasonal_storage 激活。"""
        import pyomo.environ as pyo
        from contracts import ModelInput
        import numpy as np

        # 极简模型输入（3 个典型日）
        mi = ModelInput(
            demand=np.zeros((72, 1)),        # 3 × 24h, 1 zone
            T_ambient=np.zeros(72),
            solar_irradiance=np.zeros(72),
            electricity_price=np.full(72, 50.0),
            zone_ids=["z0"],
            source_ids=["gas_boiler"],
            storage_ids=["water_tank"],
            timesteps=list(range(72)),
            cluster_weights=[0.5, 0.3, 0.2],  # 3 个典型日权重
        )

        config = _minimal_config()  # 助记函数（见下方）
        from thermanexus.optimization._base_model import _build_base_model

        m = _build_base_model(config, mi, ["capacity", "seasonal_storage"])

        assert hasattr(m, "cluster_weights"), "cluster_weights Param not injected"
        assert len(m.cluster_weights) == 3
        assert pyo.value(m.cluster_weights[0]) == pytest.approx(0.5)

        # seasonal_storage 应该已激活
        assert hasattr(m, "seasonal_soc_link"), "seasonal_soc_link not created"
    ```

    需要 `_minimal_config()` 助记函数——可在 `conftest.py` 或测试模块内定义：

    ```python
    # tests/test_base_model.py — 模块级助手
    @pytest.fixture
    def _minimal_config():
        from contracts.scenario import (
            Config, NetworkParams, NetworkConfig, TechnologyConfig,
            OptimizationConfig, SpatialConfig, TemporalConfig,
            ComfortConfig, ZoneConfig, FuelPrices, EconomicParams, Season,
        )

        z = ZoneConfig(id="z0", name="Z0")
        return Config(
            spatial=SpatialConfig(zones=[z], network=NetworkConfig(pipes=[])),
            temporal=TemporalConfig(
                heating_season=Season(start_month=11, end_month=3),
                input_resolution_h=1.0,
            ),
            technologies=TechnologyConfig(
                sources={"gas_boiler": {"enabled": True}},
                storage={"water_tank": {"enabled": True}},
            ),
            network_params=NetworkParams(),
            economic=EconomicParams(
                discount_rate=0.05,
                fuel_prices=FuelPrices.default(),
                electricity_price_CNY_per_MWh=50.0,
                grid_emission_factor_tCO2_per_MWh=0.5,
            ),
            comfort=ComfortConfig(T_min=18, T_max=22),
            optimization=OptimizationConfig.build_default(),
        )
    ```

- [ ] **Step 2: Run test to verify it fails**

    Run: `uv run pytest tests/test_base_model.py::test_cluster_weights_injected_for_investment_lp -v`
    Expected: FAIL — `m.cluster_weights` not found, `assert hasattr(m, "cluster_weights")` fails

- [ ] **Step 3: Inject `cluster_weights` Param in `_build_base_model()`**

    `thermanexus/optimization/_base_model.py` — `_build_base_model()` 中，在 Sets 和 Params 初始化后、`dispatch()` 调用前（约 line 450 附近），加入：

    ```python
    # — Cluster weights (seasonal_storage cross-typical-day SOC) —
    if model_input.cluster_weights is not None:
        # cluster_weights 是每典型日权重（长度 = K 个聚类）
        # _seasonal_storage.py 读取 cluster_weights[k]（k 为典型日索引）
        m.cluster_weights = pyo.Param(
            range(len(model_input.cluster_weights)),
            initialize=dict(enumerate(model_input.cluster_weights)),
        )
    ```

- [ ] **Step 4: Run tests to verify**

    Run: `uv run pytest tests/test_base_model.py::test_cluster_weights_injected_for_investment_lp -v`
    Expected: PASS

- [ ] **Step 5: 确认既有测试不受影响**

    Run: `uv run pytest tests/test_base_model.py -v --cov=thermanexus/optimization/_base_model.py`
    Expected: PASS

- [ ] **Step 6: Commit**

    ```bash
    git add thermanexus/optimization/_base_model.py tests/test_base_model.py
    git commit -m "fix(optimization): inject cluster_weights Param in _build_base_model

    Previously _seasonal_storage.py's hasattr(model, 'cluster_weights')
    guard always returned early because the Param was never created.
    Investment LP over-invests in seasonal storage without correct
    cross-typical-day SOC linking.

    The ModelInput already carries cluster_weights (per-cluster, length=K).
    Now _build_base_model injects it as a Pyomo Param indexed by
    range(K), enabling the seasonal_soc_link constraint.

    Co-Authored-By: Claude <noreply@anthropic.com>"
    ```

---

### 全量回归验证

- [ ] **Final Step: 全量测试 + ruff + mypy**

    ```bash
    # Fix 1-3 全量回归
    uv run ruff check thermanexus/ contracts/
    uv run mypy --strict thermanexus/ contracts/
    uv run pytest tests/ -x -q --cov=thermanexus --cov-report=term-missing

    # 显式验证南方场景不再假性不可行
    uv run python -c "
    from contracts.scenario import HeatingCurve
    c = HeatingCurve(T_amb_low=-15, T_sup_high=55, T_amb_high=20, T_sup_low=15)
    t = c.t_supply(5)   # 5C ambient → floor_heating
    print(f'floor_heating @ 5C: {t:.1f}C (expect ~25C)')
    assert 20 < t < 30, 'floor_heating curve wrong'
    "
    ```

### Verification Summary

| 步骤 | 验证命令 | 预期 |
|------|----------|------|
| Task 1 | `pytest tests/test_constraints/test_supply_temp.py::test_heating_curve_emission_type -v` | 8 条 parametrize 全部 PASS |
| Task 2 | `pytest tests/test_base_model.py -v -k "source_grade"` | 2 条 PASS |
| Task 3 | `pytest tests/test_base_model.py -v -k "cluster_weights"` | 1 条 PASS |
| 回归 | `pytest tests/ -x -q --cov=thermanexus` | 覆盖率 ≥ 80%，无回归 |
| 代码风格 | `ruff check thermanexus/ contracts/` | 无新增 lint 错误 |
| 类型 | `mypy --strict thermanexus/ contracts/` | 无新增类型错误 |
