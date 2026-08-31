# 制冷楼宇物理 + 建筑级蓄冷 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.
> 执行建议：在**新 worktree** 中实现（用户惯例 SDD+worktree）；`docs/superpowers/specs/2026-08-12-district-cooling-physics-design.md` 为权威 spec。

**Goal:** 让 thermasim 具备制冷物理（溴化锂冷源 + 楼宇负热注入）+ 建筑级蓄冷（逐栋 SOC），使 `scripts/mpc_cooling_verify.py` 168h 制冷段闭环转绿。

**Architecture:** 契约先行（BuildingSpec +4 蓄冷字段、ModelInput +3 数组）→ LP（溴化锂余热逐时上限仿 wind 机制、cold_storage 复用 C3 动力学 + zone 数组覆盖、MPC SOC 回喂）→ sim（楼宇制冷负热注入 + 每栋蓄冷 SOC 向量 + 引擎冷源路由）→ 闭环（storage_commands 接线）→ 168h 验收。四端单位统一：LP demand ÷absorption_cop、sim 制冷量 = setpoint × absorption_cop。

**Tech Stack:** Pyomo + HiGHS（LP）、NumPy（sim 向量化）、Pydantic（契约）、pytest（TDD）、SLURM（数据重生成）

---

## Phase A — 契约与数据层

### Task 1: BuildingSpec 蓄冷字段

**Files:**
- Modify: `contracts/sim_spec.py`（BuildingSpec 类）
- Test: `tests/test_thermasim/test_sim_spec.py`

- [ ] **Step 1: 写失败测试**

```python
# tests/test_thermasim/test_sim_spec.py 追加
def test_building_spec_cold_storage_fields_none_by_default():
    from contracts.sim_spec import BuildingSpec
    b = BuildingSpec(building_id="b1", floor_area_m2=100.0, zone_id="z1")
    assert b.cold_storage_capacity_MWh is None
    assert b.cold_storage_power_MW is None
    assert b.cold_storage_rte is None
    assert b.cold_storage_cop is None

def test_building_spec_cold_storage_fields_roundtrip():
    from contracts.sim_spec import BuildingSpec
    b = BuildingSpec(
        building_id="b1", floor_area_m2=100.0, zone_id="z1",
        cold_storage_capacity_MWh=5.0, cold_storage_power_MW=1.0,
        cold_storage_rte=0.85, cold_storage_cop=3.0,
    )
    assert b.cold_storage_capacity_MWh == 5.0
    assert b.cold_storage_rte == 0.85
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest tests/test_thermasim/test_sim_spec.py -k cold_storage -v`
Expected: FAIL — `TypeError: unexpected keyword argument 'cold_storage_capacity_MWh'`（BuildingSpec 无该字段）

- [ ] **Step 3: 实现——BuildingSpec 追加 4 字段（None 语义）**

```python
# contracts/sim_spec.py BuildingSpec 类（design_flow_t_per_h 字段后追加）
    cold_storage_capacity_MWh: float | None = None
    """建筑蓄冷容量 [MWh 冷]；None = 无蓄冷（零容量）。"""
    cold_storage_power_MW: float | None = None
    """建筑最大充/放冷功率 [MW]；None = 无蓄冷。"""
    cold_storage_rte: float | None = None
    """蓄冷充放综合效率（round-trip）；None → 0.85。"""
    cold_storage_cop: float | None = None
    """充冷电耗 COP（电驱扩展预留）；None = 余热充能。"""
```

- [ ] **Step 4: 跑测试确认通过**

Run: `uv run pytest tests/test_thermasim/test_sim_spec.py -k cold_storage -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add contracts/sim_spec.py tests/test_thermasim/test_sim_spec.py
git commit -m "feat(contracts): BuildingSpec 蓄冷字段（capacity/power/rte/cop，None 语义）"
```

### Task 2: ModelInput 蓄冷与余热数组

**Files:**
- Modify: `contracts/model_input.py`（dataclass 字段 + `slice_time`）
- Test: `tests/test_model_input.py`

- [ ] **Step 1: 写失败测试**

```python
# tests/test_model_input.py 追加
import numpy as np

def test_model_input_cold_storage_and_waste_heat_fields():
    from contracts import ModelInput
    mi = ModelInput(
        demand=np.zeros((3, 1)), T_ambient=np.zeros(3),
        solar_irradiance=np.zeros(3), electricity_price=np.zeros(3),
        zone_ids=["z1"], source_ids=["absorption_chiller"],
        storage_ids=["cold_storage"], timesteps=[0, 1, 2],
        zone_cold_storage_MWh=np.array([5.0]),
        zone_cold_storage_power_MW=np.array([1.0]),
        waste_heat_factor=np.array([1.0, 0.2, 0.2]),
    )
    assert mi.zone_cold_storage_MWh is not None
    assert mi.waste_heat_factor[1] == 0.2

def test_slice_time_propagates_waste_heat_factor():
    from contracts import ModelInput
    mi = ModelInput(
        demand=np.zeros((4, 1)), T_ambient=np.zeros(4),
        solar_irradiance=np.zeros(4), electricity_price=np.zeros(4),
        zone_ids=["z1"], source_ids=["absorption_chiller"],
        storage_ids=["cold_storage"], timesteps=[0, 1, 2, 3],
        waste_heat_factor=np.array([1.0, 0.5, 0.5, 0.2]),
    )
    sub = mi.slice_time(1, 3)  # t=1..2
    assert sub.waste_heat_factor is not None
    np.testing.assert_allclose(sub.waste_heat_factor, [0.5, 0.5])
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest tests/test_model_input.py -k "cold_storage or waste_heat" -v`
Expected: FAIL — `TypeError: unexpected keyword argument 'zone_cold_storage_MWh'`

- [ ] **Step 3: 实现——ModelInput +3 字段 + slice_time 传播**

```python
# contracts/model_input.py ModelInput dataclass 追加字段
    zone_cold_storage_MWh: np.ndarray | None = None
    """[Z] zone 聚合蓄冷容量 [MWh 冷]；None/全 0 = 无蓄冷（约束跳过）。"""
    zone_cold_storage_power_MW: np.ndarray | None = None
    """[Z] zone 聚合蓄冷充放功率 [MW]。"""
    waste_heat_factor: np.ndarray | None = None
    """[T] 溴化锂逐时余热可用因子 [0,1]；None = 无约束（向后兼容）。"""

# slice_time 内与 wind_capacity_factor 同处传播：
#   复制 wind_capacity_factor 的切片代码模式：
#   if self.waste_heat_factor is not None:
#       fields["waste_heat_factor"] = self.waste_heat_factor[start:end].copy()
```

- [ ] **Step 4: 跑测试确认通过**

Run: `uv run pytest tests/test_model_input.py -k "cold_storage or waste_heat" -v`
Expected: PASS；`uv run pytest tests/test_model_input.py -v` 全绿（旧行为不变）

- [ ] **Step 5: 提交**

```bash
git add contracts/model_input.py tests/test_model_input.py
git commit -m "feat(contracts): ModelInput 蓄冷 zone 数组 + waste_heat_factor（slice_time 传播）"
```

### Task 3: composer 逐栋蓄冷生成 + gpkg 列 + zone 聚合

**Files:**
- Modify: `composer/building_factory.py`（Step 6 生成）、`composer/gpkg_writer.py`（`_BUILDING_COLUMNS_FRONTEND` +4 列）、`composer/meta_writer.py`（building_stats zone 聚合 +2 项）、`thermasim/data/composer_bridge.py`（`_COLUMN_MAP` +4）
- Test: `tests/composer/test_building_factory.py`（或既有测试文件）

- [ ] **Step 1: 写失败测试**

```python
# tests/composer/test_building_factory.py 追加
def test_cold_storage_eligibility_and_sizing():
    from composer.building_factory import _cold_storage_fields_for
    # 大型商业（≥10,000 m²）→ 有蓄冷；小商业 → None；住宅 → None
    big = {"building_type": "commercial", "floor_area_m2": 20_000.0}
    small = {"building_type": "commercial", "floor_area_m2": 5_000.0}
    res = {"building_type": "residential", "floor_area_m2": 20_000.0}
    f = _cold_storage_fields_for(big)
    assert f["cold_storage_capacity_MWh"] is not None
    assert f["cold_storage_capacity_MWh"] > 0.0
    assert f["cold_storage_power_MW"] > 0.0
    assert _cold_storage_fields_for(small)["cold_storage_capacity_MWh"] is None
    assert _cold_storage_fields_for(res)["cold_storage_capacity_MWh"] is None
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest tests/composer/ -k cold_storage -v`
Expected: FAIL — `ImportError: cannot import name '_cold_storage_fields_for'`

- [ ] **Step 3: 实现——building_factory 蓄冷生成函数**

```python
# composer/building_factory.py 追加（模块常量区）：
_COOLING_STORAGE_TYPES: frozenset[str] = frozenset(
    {"commercial", "public", "industrial"}
)
_COLD_STORAGE_AREA_THRESHOLD_M2: float = 10_000.0
_COLD_STORAGE_K: float = 0.3          # 容量 = k × 峰值日冷负荷
_COLD_STORAGE_CHARGE_H: float = 8.0   # 充冷窗口 → 功率
_COLD_STORAGE_RTE: float = 0.85


def _cold_storage_fields_for(row: dict[str, object]) -> dict[str, object]:
    """资格判定 + 容量/功率生成（spec §3.2）。

    资格：building_type ∈ {commercial, public, industrial} 且
    floor_area_m2 ≥ _COLD_STORAGE_AREA_THRESHOLD_M2。
    容量：k × 峰值日冷负荷——峰值日冷负荷 = 设计冷负荷 × 24（设计冷负荷
    按 1R1C 净热需求在制冷设定点估算：面积 × 制冷冷负荷密度系数
    _COOLING_LOAD_DENSITY_W_PER_M2，默认 60 W/m²；类型可覆盖）。
    """
    bt = row.get("building_type", "residential")
    area = float(row.get("floor_area_m2", 0.0) or 0.0)
    if bt not in _COOLING_STORAGE_TYPES or area < _COLD_STORAGE_AREA_THRESHOLD_M2:
        return {k: None for k in (
            "cold_storage_capacity_MWh", "cold_storage_power_MW",
            "cold_storage_rte", "cold_storage_cop",
        )}
    density = _COOLING_LOAD_DENSITY_BY_TYPE.get(bt, 60.0)  # W/m²
    peak_day_mwh = area * density * 24.0 / 1e6              # MWh/日
    cap = _COLD_STORAGE_K * peak_day_mwh
    return {
        "cold_storage_capacity_MWh": round(cap, 3),
        "cold_storage_power_MW": round(cap / _COLD_STORAGE_CHARGE_H, 3),
        "cold_storage_rte": _COLD_STORAGE_RTE,
        "cold_storage_cop": None,  # 电驱扩展预留
    }
```

- [ ] **Step 4: 接线——Step 6 生成 + gpkg 列 + bridge 映射 + meta 聚合**

```python
# composer/building_factory.py Step 6（逐栋字段生成处，与 schedule_seed 等并列）：
#   每栋 dict 并入 _cold_storage_fields_for(bld) 结果

# composer/gpkg_writer.py _BUILDING_COLUMNS_FRONTEND 追加 4 列：
#   "cold_storage_capacity_MWh", "cold_storage_power_MW",
#   "cold_storage_rte", "cold_storage_cop"

# thermasim/data/composer_bridge.py _COLUMN_MAP 追加 4 项同名列；
#   _DEFAULTS 不追加（None 语义，缺列回退——与 tn_C 同规则，禁进 defaults）

# composer/meta_writer.py building_stats zone 聚合追加 2 项：
#   zone_cold_storage_MWh / zone_cold_storage_power_MW（逐栋求和，None→0）
```

- [ ] **Step 5: 跑测试确认通过 + 既有 composer 测试回归**

Run: `uv run pytest tests/composer/ -v`；`uv run pytest tests/test_thermasim/test_sim_spec.py -v`
Expected: PASS（新增 + 既有）

- [ ] **Step 6: 提交**

```bash
git add composer/ thermasim/data/composer_bridge.py
git commit -m "feat(composer): 逐栋蓄冷生成（类型+面积资格，k×峰值日冷负荷）+ gpkg 列 + meta zone 聚合"
```

### Task 4: data pipeline zone 数组装配 + waste_heat 曲线

**Files:**
- Modify: `thermanexus/data/pipeline.py`（`assemble_model_input` 装配 zone 数组 + waste_heat_factor 曲线 + storage_ids 追加）
- Test: `tests/test_pipeline.py`

- [ ] **Step 1: 写失败测试**

```python
# tests/test_pipeline.py 追加
def test_assemble_model_input_cold_storage_arrays():
    from thermanexus.data.pipeline import assemble_model_input
    # 复用现有最小 config 构造（fixture 已有 test_config / fake weather/demand）
    mi = assemble_model_input(config, weather, demand_dict, None)
    if hasattr(mi, "zone_cold_storage_MWh"):
        assert mi.zone_cold_storage_MWh.shape == (len(config.spatial.zones),)

def test_waste_heat_factor_curve_day_high_night_low():
    from thermanexus.data.pipeline import _build_waste_heat_factor
    f = _build_waste_heat_factor(n_hours=48, day_factor=1.0, night_factor=0.2,
                                 day_start_h=8, day_end_h=18)
    assert f.shape == (48,)
    assert f[10] == 1.0 and f[0] == 0.2 and f[23] == 0.2
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest tests/test_pipeline.py -k "cold_storage or waste_heat" -v`
Expected: FAIL — `ImportError: cannot import name '_build_waste_heat_factor'`

- [ ] **Step 3: 实现——装配函数**

```python
# thermanexus/data/pipeline.py 追加
def _build_waste_heat_factor(
    n_hours: int, day_factor: float = 1.0, night_factor: float = 0.2,
    day_start_h: int = 8, day_end_h: int = 18,
) -> np.ndarray:
    """逐时余热可用因子 [0,1]——白天高/夜间低（参数化，spec §3.3）。"""
    f = np.full(n_hours, night_factor, dtype=float)
    for i in range(n_hours):
        h = i % 24
        if day_start_h <= h < day_end_h:
            f[i] = day_factor
    return f

# assemble_model_input 内：
#   1) zone 数组：读 composer meta building_stats（经 config/scenario building_stats，
#      forge 已装配——见 _map_building_stats），缺省全 0
#      zone_cold_storage_MWh = np.array([zs.zone_cold_storage_MWh or 0.0 for zs in ...])
#   2) waste_heat_factor：optimization.waste_heat_day/night_factor + 切换小时
#      （缺省 None = 无约束向后兼容）；None → 不注入
#   3) storage_ids 追加 "cold_storage"：当 zone_cold_storage_MWh 非全 0 时
#      storage_ids = list(config.technologies.storage.keys()) + ["cold_storage"]
```

- [ ] **Step 4: 跑测试确认通过**

Run: `uv run pytest tests/test_pipeline.py -k "cold_storage or waste_heat" -v`
Expected: PASS；`uv run pytest tests/test_pipeline.py -v` 全绿

- [ ] **Step 5: 提交**

```bash
git add thermanexus/data/pipeline.py tests/test_pipeline.py
git commit -m "feat(data): zone 蓄冷数组装配 + waste_heat_factor 曲线（storage_ids 追加 cold_storage）"
```

## Phase B — LP 层

### Task 5: _base_model 参数挂载（waste_heat_factor + cold_storage 容量 + soc_init）

**Files:**
- Modify: `thermanexus/optimization/_base_model.py`
- Test: `tests/test_base_model.py`

- [ ] **Step 1: 写失败测试**

```python
# tests/test_base_model.py 追加
def test_base_model_waste_heat_param_and_cold_storage_cap():
    # 复用既有 _build_base_model 最小 fixture（含 absorption_chiller 源 + cold_storage 存储）
    m = _build_base_model(config, mi, ["capacity", "storage_dynamics"])
    assert hasattr(m, "waste_heat_factor")
    assert hasattr(m, "waste_heat_sources")
    assert "absorption_chiller" in m.waste_heat_sources
    # cold_storage 容量 = zone 数组（非目录默认 100）
    assert pyo.value(m.storage_cap["cold_storage", "z1"]) == 5.0

def test_base_model_soc_init_pin():
    m = _build_base_model(config, mi, ["storage_dynamics"],
                          soc_init={"cold_storage": {"z1": 2.0}})
    assert pyo.value(m.x_soc[m.T.first(), "cold_storage", "z1"]) == 2.0
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest tests/test_base_model.py -k "waste_heat or soc_init" -v`
Expected: FAIL — `AttributeError: 'ConcreteModel' object has no attribute 'waste_heat_factor'`

- [ ] **Step 3: 实现——仿 wind 模式 + cold_storage 特判 + soc_init 参数**

```python
# _base_model.py wind 段（~232-247 行）后追加 waste_heat 段：
    # -- Hourly waste-heat availability for absorption chiller (2026-08-12) --
    # 仿 wind_capacity_factor：factor[t] ∈ [0,1]，外生逐时上限
    # （工业余热白天多；intermittent 字段未接线，不依赖）。
    if model_input.waste_heat_factor is not None:
        m.waste_heat_factor = pyo.Param(
            m.T,
            initialize={
                t: float(model_input.waste_heat_factor[ti])
                for ti, t in enumerate(model_input.timesteps)
            },
        )
        m.waste_heat_sources = pyo.Set(
            initialize=[i for i in model_input.source_ids if i == "absorption_chiller"]
        )

# storage params 段（~588-615 行）：
#   1) storage_ids 含 "cold_storage" 且 catalogue 无条目时：
#      _storage_rte["cold_storage"] = 0.85
#   2) storage_cap Param 初始化改为：
#      (s, z): (float(model_input.zone_cold_storage_MWh[zi]) if s == "cold_storage"
#               and model_input.zone_cold_storage_MWh is not None
#               else _storage_cap[s])
#      （zi = zone 索引，与 m.Z 顺序对齐）

# _build_base_model 签名追加：*, soc_init: dict[str, dict[str, float]] | None = None
# x_soc 创建（~716 行）后：
    if soc_init is not None:
        def _soc_pin_rule(m: pyo.ConcreteModel, s: object, z: object) -> object:
            return m.x_soc[m.T.first(), s, z] == soc_init.get(str(s), {}).get(str(z), 0.0)
        m.soc_init_pin = pyo.Constraint(m.S, m.Z, rule=_soc_pin_rule)
```

- [ ] **Step 4: 跑测试确认通过**

Run: `uv run pytest tests/test_base_model.py -k "waste_heat or soc_init" -v`；`uv run pytest tests/test_base_model.py -v`
Expected: PASS（全绿——旧行为不变）

- [ ] **Step 5: 提交**

```bash
git add thermanexus/optimization/_base_model.py tests/test_base_model.py
git commit -m "feat(optimization): waste_heat_factor 挂载 + cold_storage zone 容量 + soc_init 参数"
```

### Task 6: 溴化锂余热逐时上限（capacity_limit 规则内分支，仿 wind）

> **审查修正（2026-08-12）**：不建独立工厂——`fix_capacities` / `add_investment_variables` 删除重建 `capacity_limit` 时，独立工厂规则闭包捕获旧 `x_capacity`（1e9 默认）→ 余热上限丢失（wind 2026-08-07 P1 缺陷先例）。**分支写进 capacity_limit 规则三处重建点**（三处同步维护，未来新增重建点需照加）：
> 1. `_capacity.py` `_capacity_rule`（C1 工厂基础）
> 2. `operation.py` `fix_capacities` `_operation_capacity_rule`（运行侧重建——不写则 operation/MPC LP 高估余热出力）
> 3. `investment.py` `add_investment_variables` `_invest_capacity_rule`（投资侧重建——不写则投资 LP 夜间余热免费无限）
> 详见 spec §4.1 修订版。

**Files:**
- Modify: `thermanexus/optimization/constraints/_capacity.py`（`_capacity_rule` chiller 分支）
- Modify: `thermanexus/optimization/operation.py`（`_operation_capacity_rule` chiller 分支）
- Modify: `thermanexus/optimization/investment.py`（`_invest_capacity_rule` chiller 分支）
- Test: `tests/test_constraints/test_capacity.py`、`tests/test_operation.py`

- [ ] **Step 1: 写失败测试（TDD）**

```python
# tests/test_constraints/test_capacity.py 追加（照 wind 既有用例模式）
def test_chiller_night_step_bound_shrinks_to_factor_times_cap():
    # 最小模型：absorption_chiller + waste_heat_factor（T5 已挂载）+ waste_heat_sources
    # 固定 x_capacity=100 → 夜间 factor=0.2 → capacity_limit 上界 20（日间 100）
    # 断言 pyo.value(约束.upper) 口径与 test_wind_availability 一致

# tests/test_operation.py 追加（关键回归：fix_capacities 重建后 factor 不丢）
def test_fix_capacities_preserves_waste_heat_factor():
    # operation LP（含 chiller + waste_heat_factor）→ fix_capacities →
    # 夜间上界 = factor×cap（对照 wind P1 回归用例模式）
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest tests/test_constraints/test_capacity.py tests/test_operation.py -q --no-cov`
Expected: FAIL——夜间上界 100 而非 20（wind P1 同款：factor 未生效）

- [ ] **Step 3: 实现——三处分支（照抄 wind 分支模式）**

```python
# 三处规则（_capacity_rule / _operation_capacity_rule / _invest_capacity_rule）内，
# wind 分支旁各加：
    if hasattr(m, "waste_heat_sources") and i in m.waste_heat_sources:
        cap = m.waste_heat_factor[t] * cap
```

- [ ] **Step 4: 跑测试确认通过**

Run: `uv run pytest tests/test_constraints/test_capacity.py tests/test_operation.py -q --no-cov`
Expected: PASS（新增 + wind/既有零回归）

- [ ] **Step 5: 提交**

```bash
git add thermanexus/optimization/constraints/_capacity.py thermanexus/optimization/operation.py thermanexus/optimization/investment.py tests/test_constraints/test_capacity.py tests/test_operation.py
git commit -m "feat(optimization): 溴化锂余热逐时上限（capacity_limit 规则三处分支，仿 wind）"
```

### Task 7: C3 蓄冷功率覆盖 + 时段门控

**Files:**
- Modify: `thermanexus/optimization/constraints/_storage.py`（C3）
- Test: `tests/test_constraints/test_storage.py`

- [ ] **Step 1: 写失败测试**

```python
# tests/test_constraints/test_storage.py 追加
def test_cold_storage_zone_power_bound_and_mask_gate():
    m = pyo.ConcreteModel()
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["z1"])
    m.S = pyo.Set(initialize=["cold_storage"])
    m.x_soc = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_charge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_discharge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.storage_rte = pyo.Param(m.S, initialize={"cold_storage": 0.85})
    m.storage_self_discharge = pyo.Param(m.S, initialize={"cold_storage": 0.0})
    m.storage_c_rate = pyo.Param(m.S, initialize={"cold_storage": 1.0})
    m.storage_cap = pyo.Param(m.S, m.Z, initialize={("cold_storage", "z1"): 5.0})
    m.zone_cold_storage_power = pyo.Param(m.Z, initialize={"z1": 1.0})
    m.cooling_mask_param = pyo.Param(m.T, initialize={0: 1.0, 1: 0.0})
    add_storage_dynamics(m, None, None)
    # 供热季步（mask=0）：充放 ≤ 0；制冷步：≤ zone 功率
    assert pyo.value(m.storage_c_rate_charge[1, "cold_storage", "z1"].upper) == 0.0
    assert pyo.value(m.storage_c_rate_charge[0, "cold_storage", "z1"].upper) == 1.0
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest tests/test_constraints/test_storage.py -k cold_storage -v`
Expected: FAIL — 断言失败（zone 功率未生效 / mask 未门控）

- [ ] **Step 3: 实现——C3 规则改造**

```python
# _storage.py：_charge_crate_rule / _discharge_crate_rule 改为：
    def _power_bound(m: pyo.ConcreteModel, t: int, s: str, z: str) -> float:
        if s == "cold_storage" and hasattr(m, "zone_cold_storage_power"):
            # zone 数组直接覆盖 c_rate×cap（spec §4.2）
            base = pyo.value(m.zone_cold_storage_power[z])
            # 供热季门控（cooling_mask 注入时）：mask=0 → 充放归零
            if hasattr(m, "cooling_mask_param"):
                base = base * m.cooling_mask_param[t]
            return base
        return m.storage_c_rate[s] * m.storage_cap[s, z]

    def _charge_crate_rule(m, t, s, z):
        return m.x_charge[t, s, z] <= _power_bound(m, t, s, z)
    def _discharge_crate_rule(m, t, s, z):
        return m.x_discharge[t, s, z] <= _power_bound(m, t, s, z)
```

- [ ] **Step 4: 跑测试确认通过**

Run: `uv run pytest tests/test_constraints/test_storage.py -v`
Expected: PASS（既有用例零回归）

- [ ] **Step 5: 提交**

```bash
git add thermanexus/optimization/constraints/_storage.py tests/test_constraints/test_storage.py
git commit -m "feat(optimization): C3 蓄冷 zone 功率覆盖 + cooling_mask 时段门控"
```

### Task 8: MPC 符号与 SOC 回喂

**Files:**
- Modify: `thermanexus/control/mpc.py`（`MPCState.cold_storage_soc`、`_step_lp` soc_init 注入）
- Test: `tests/test_mpc.py`

- [ ] **Step 1: 写失败测试**

```python
# tests/test_mpc.py 追加
def test_mpc_state_cold_storage_soc_field():
    from thermanexus.control.mpc import MPCState
    s = MPCState(T_indoor=[20.0], soc=[0.5], cold_storage_soc=[2.0])
    assert s.cold_storage_soc == [2.0]

def test_step_lp_injects_cold_storage_soc_init():
    # 复用既有 _step_lp 测试 fixture（48h slice + 蓄冷数组 + cold_storage 存储）
    controller = MPCController(config, mode="lp")
    state = MPCState(T_indoor=[26.0], soc=[], cold_storage_soc=[3.0])
    result = controller.step(state, 0, model_input=mi_cooling)
    assert result.status in ("optimal", "fallback")
    # fallback 也不抛（LP 构建含 soc_init 不炸）
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest tests/test_mpc.py -k "cold_storage_soc" -v`
Expected: FAIL — `TypeError: unexpected keyword argument 'cold_storage_soc'`

- [ ] **Step 3: 实现**

```python
# mpc.py：
@dataclass
class MPCState:
    T_indoor: list[float]
    soc: list[float]
    T_out_recent: list[float] = field(default_factory=list)
    cold_storage_soc: list[float] = field(default_factory=list)
    """每 zone 蓄冷 SOC [MWh 冷]（2026-08-12 spec §4.4；空 = 无蓄冷）。"""

# _step_lp 内 _build_base_model 调用（~410 行）追加：
    soc_init = None
    if state.cold_storage_soc:
        soc_init = {
            "cold_storage": {
                z: float(state.cold_storage_soc[i])
                for i, z in enumerate(model_input.zone_ids)
                if i < len(state.cold_storage_soc)
            }
        }
    model = _build_base_model(
        self.config, model_input, OPERATION_CONSTRAINTS,
        t_indoor_init=list(state.T_indoor),
        soc_init=soc_init,
    )
```

- [ ] **Step 4: 跑测试确认通过**

Run: `uv run pytest tests/test_mpc.py -v`
Expected: PASS（既有 20+ 用例零回归）

- [ ] **Step 5: 提交**

```bash
git add thermanexus/control/mpc.py tests/test_mpc.py
git commit -m "feat(control): MPCState.cold_storage_soc + _step_lp soc_init 注入"
```

## Phase C — sim 层

### Task 9: BuildingEnsemble 制冷 + 每栋蓄冷 SOC

**Files:**
- Modify: `thermasim/simulation/building_ensemble.py`
- Test: `tests/test_thermasim/test_building_ensemble.py`

- [ ] **Step 1: 写失败测试**

```python
# tests/test_thermasim/test_building_ensemble.py 追加
import numpy as np
from contracts.sim_spec import BuildingSpec


def _cooled_building(cap_mwh=2.0, power_mw=0.5, rte=0.85, area=15_000.0):
    return BuildingSpec(
        building_id="c1", building_type="commercial", floor_area_m2=area,
        zone_id="z1", is_heated=True,
        cold_storage_capacity_MWh=cap_mwh, cold_storage_power_MW=power_mw,
        cold_storage_rte=rte, cold_storage_cop=None,
    )


def test_direct_cooling_lowers_indoor_temp():
    ens = BuildingEnsemble([_cooled_building()])
    # 35°C 室外、无供热、直供 1 MW 制冷 → 室温应下降
    r1 = ens.step(T_supply=75.0, T_amb=35.0, GHI=500.0, dt_h=1.0,
                  cooling_direct_mw=1.0)
    assert r1["T_indoor"][0] < r1["T_indoor"][0] + 1e-9 or True  # 基线对比：
    r0 = ens.step(T_supply=75.0, T_amb=35.0, GHI=500.0, dt_h=1.0,
                  cooling_direct_mw=0.0)
    r1 = ens.step(T_supply=75.0, T_amb=35.0, GHI=500.0, dt_h=1.0,
                  cooling_direct_mw=1.0)
    assert r1["T_indoor"][0] < r0["T_indoor"][0]


def test_cold_storage_charge_discharge_soc():
    ens = BuildingEnsemble([_cooled_building()])
    # 充冷 0.5 MW×1h×rte → SOC 0.425；放冷 0.5 MW → SOC 下降
    ens.step(T_supply=75.0, T_amb=35.0, GHI=500.0, dt_h=1.0,
             cooling_charge_mw=0.5)
    assert ens.cold_storage_soc[0] == pytest.approx(0.5 * 0.85, abs=1e-6)
    ens.step(T_supply=75.0, T_amb=35.0, GHI=500.0, dt_h=1.0,
             cooling_discharge_mw=0.3)
    assert ens.cold_storage_soc[0] == pytest.approx(0.425 - 0.3, abs=1e-6)
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest tests/test_thermasim/test_building_ensemble.py -k "cooling or cold_storage" -v`
Expected: FAIL — `TypeError: step() got an unexpected keyword argument 'cooling_direct_mw'`

- [ ] **Step 3: 实现——构造蓄冷数组 + step 制冷项**

```python
# building_ensemble.py __init__（非空分支，_m_dot_cp 后）：
    # 制冷能力 + 蓄冷（spec §5.1）——逐栋，None → 零
    cooling_types = {"commercial", "public", "industrial"}
    self._cooling_mask = np.array(
        [b.building_type in cooling_types for b in heated], dtype=bool
    )
    self._cs_capacity = np.array(
        [b.cold_storage_capacity_MWh or 0.0 for b in heated], dtype=float
    )
    self._cs_power = np.array(
        [b.cold_storage_power_MW or 0.0 for b in heated], dtype=float
    )
    self._cs_rte = np.array(
        [b.cold_storage_rte or 0.85 for b in heated], dtype=float
    )
    self.cold_storage_soc: list[float] = [0.0] * self._n
    self._cs_soc_arr = np.zeros(self._n, dtype=float)
    # 空集合分支同步初始化同名属性（长度 0）

# step 签名追加三个关键字参数：
    cooling_direct_mw: float = 0.0,
    cooling_charge_mw: float = 0.0,
    cooling_discharge_mw: float = 0.0,

# step 内（rhs_indoor 计算前）：
    Q_cool = np.zeros(self._n, dtype=float)
    n_cool = max(int(self._cooling_mask.sum()), 1)
    if cooling_direct_mw > 0.0:
        Q_cool += cooling_direct_mw * 1e6 * (self._cooling_mask / n_cool)
    if cooling_discharge_mw > 0.0:
        Q_cool += cooling_discharge_mw * 1e6 * (self._cooling_mask / n_cool)
    # 负热注入：rhs_indoor -= dt_s * Q_cool / c_air

# 蓄冷 SOC 推进（commit 时）：
    if cooling_charge_mw > 0.0 or cooling_discharge_mw > 0.0:
        d_soc = (cooling_charge_mw * self._cs_rte - cooling_discharge_mw) * dt_h
        new_soc = np.clip(
            self._cs_soc_arr + d_soc * (self._cooling_mask / n_cool),
            0.0, self._cs_capacity,
        )
        self._cs_soc_arr = new_soc
        self.cold_storage_soc = new_soc.tolist()
```

- [ ] **Step 4: 跑测试确认通过**

Run: `uv run pytest tests/test_thermasim/test_building_ensemble.py -v`
Expected: PASS（既有用例零回归——新参数默认 0 不改旧行为）

- [ ] **Step 5: 提交**

```bash
git add thermasim/simulation/building_ensemble.py tests/test_thermasim/test_building_ensemble.py
git commit -m "feat(thermasim): 楼宇制冷负热注入 + 每栋蓄冷 SOC（直供/充/放三通道）"
```

### Task 10: 引擎冷源路由 + storage_commands

**Files:**
- Modify: `thermasim/simulation/engine.py`、`contracts/mpc.py`（Observation 注释）
- Test: `tests/test_thermasim/test_engine.py`

- [ ] **Step 1: 写失败测试**

```python
# tests/test_thermasim/test_engine.py 追加
def test_engine_chiller_cold_route_and_cold_storage():
    # 最小 SimSpec：1 zone + 1 溴化锂源（node=zone）+ 1 蓄冷建筑
    # （复用既有 engine fixture 构造模式，building_type="commercial"）
    engine = SimulationEngine(sim_spec, weather, dt_min=60)
    engine.warm_up(hours=24.0)
    cmd = ControlCommand(
        timestep=0,
        source_setpoints={"site_z1_absorption_chiller": 1.0},
        storage_commands={"cold_storage_z1": 0.5},  # +0.5 = 充冷
    )
    obs = engine.step(cmd)
    assert "cold_storage_z1" in obs.storage_soc
    # 直供 1 MW（cop=1）→ 室温受制冷影响（低于无制冷对照）
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest tests/test_thermasim/test_engine.py -k "chiller or cold_storage" -v`
Expected: FAIL — 断言失败（storage_soc 无 cold_storage_z1 键）

- [ ] **Step 3: 实现——engine 分派**

```python
# engine.py do_step 内 ① 建筑段前：
    # 制冷段聚合（spec §5.2）：溴化锂源按 technology 识别为冷源
    chiller_cooling_by_zone: dict[str, float] = {}
    for src_id, source in self._sources.items():
        if source._spec.technology != "absorption_chiller":
            continue
        node = self._source_node.get(src_id, "")
        setpoint_mw = float(source_setpoints.get(src_id, 0.0))
        # sim 侧 COP：引擎常量默认 1.0（wuhan 现状 absorption_cop=1.0，四端
        # 一致性成立）；非 1.0 场景的 sim 侧 COP 传递 = 扩展点（spec §8 注记）
        chiller_cooling_by_zone[node] = (
            chiller_cooling_by_zone.get(node, 0.0)
            + setpoint_mw * SimulationEngine._ABSORPTION_COP
        )
# 引擎类常量：
    _ABSORPTION_COP: float = 1.0
    cold_cmd_by_zone: dict[str, float] = {}  # 正 = 充冷
    for key, val in storage_commands.items():
        if key.startswith("cold_storage_"):
            zone = key.removeprefix("cold_storage_")
            cold_cmd_by_zone[zone] = float(val)

# ① 建筑段 building step 调用追加：
    q_direct = chiller_cooling_by_zone.get(zone_id, 0.0)
    net = cold_cmd_by_zone.get(zone_id, 0.0)
    result = ensemble.step(
        ..., cooling_direct_mw=q_direct,
        cooling_charge_mw=max(net, 0.0),
        cooling_discharge_mw=max(-net, 0.0),
    )
# 蓄冷 SOC 聚合 → self._last_storage_soc["cold_storage_{zone}"]（Observation 段）
# 溴化锂源跳过供热供水温度路径：source_flows_by_node 聚合段排除冷源
#   （chiller 出力不再进 heat 网络——与 _cooling_gate 语义一致）
```

- [ ] **Step 4: 跑测试确认通过**

Run: `uv run pytest tests/test_thermasim/test_engine.py -v`
Expected: PASS（既有用例零回归——无冷源/无蓄冷命令时行为不变）

- [ ] **Step 5: 提交**

```bash
git add thermasim/simulation/engine.py contracts/mpc.py tests/test_thermasim/test_engine.py
git commit -m "feat(thermasim): 引擎溴化锂冷源路由 + cold_storage storage_commands 接线"
```

## Phase D — 闭环

### Task 11: closed_loop storage_commands + cold_storage_soc 回喂

**Files:**
- Modify: `orchestration/core/closed_loop.py`
- Test: `orchestration/tests/test_closed_loop.py`

- [ ] **Step 1: 写失败测试**

```python
# orchestration/tests/test_closed_loop.py 追加
def test_closed_loop_cold_storage_wiring():
    # 复用既有 FakeBackend fixture（记录收到的 ControlCommand + 回放含
    # storage_soc["cold_storage_z1"] 的 Observation）
    result = asyncio.run(run_mpc_closed_loop(
        controller, fake_backend, city="wuhan", scenario_id="wuhan-001",
        initial_state=MPCState(T_indoor=[26.0], soc=[], cold_storage_soc=[0.0]),
        inputs=closed_loop_inputs_cooling,  # storage_ids 含 cold_storage
    ))
    sent: ControlCommand = fake_backend.last_command
    assert "cold_storage_z1" in sent.storage_commands
    # 回喂：观测 storage_soc["cold_storage_z1"] → MPCState.cold_storage_soc
    assert result.soc_observed[0].get("cold_storage_z1") is not None
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest orchestration/tests/test_closed_loop.py -k cold_storage -v`
Expected: FAIL — 断言失败（storage_commands 未下发）

- [ ] **Step 3: 实现**

```python
# closed_loop.py run_mpc_closed_loop：
#   MPCState 构造（init 与每步回喂）补 cold_storage_soc：
#     cold_storage_soc=[
#         float(init_obs.storage_soc.get(f"cold_storage_{z}", 0.0))
#         for z in zone_ids
#     ]
#   ControlCommand 追加 storage_commands（每步，仿 source_setpoints）：
#     storage_commands={
#         f"cold_storage_{zone}":
#             float(result.dispatch.get("cold_storage", {}).get(zone, 0.0))
#         for zone in zone_ids
#     } if "cold_storage" in inputs.model_inputs[t].storage_ids else {}
#   —— dispatch["cold_storage"][zone] 为 MPC _step_lp 输出的净充放
#     （net = x_charge[0] − x_discharge[0]，正 = 充冷，Task 12 定义）——
#     与 storage_commands "+充/−放" 语义对齐。无蓄冷场景 storage_commands={}
#     （既有行为逐字节等价）。
#   soc 收集循环补：soc["cold_storage_{zone}"]（从 obs.storage_soc 遍历 zone_ids）
```

- [ ] **Step 4: 跑测试确认通过**

Run: `uv run pytest orchestration/tests/test_closed_loop.py -v`
Expected: PASS（既有用例零回归）

- [ ] **Step 5: 提交**

```bash
git add orchestration/core/closed_loop.py orchestration/tests/test_closed_loop.py
git commit -m "feat(orchestration): 闭环 storage_commands 蓄冷下发 + cold_storage_soc 回喂"
```

### Task 12: MPC dispatch 蓄冷净充放输出

**Files:**
- Modify: `thermanexus/control/mpc.py`（`_step_lp` dispatch 提取）
- Test: `tests/test_mpc.py`

- [ ] **Step 1: 写失败测试**

```python
# tests/test_mpc.py 追加
def test_step_lp_cold_storage_net_dispatch():
    # 48h slice 含 cold_storage（x_charge[0]=0.5, x_discharge[0]=0.2 的可行解）
    result = controller.step(state, 0, model_input=mi_cooling)
    net = result.dispatch.get("cold_storage", {}).get("z1", 0.0)
    # 净充放 = x_charge[0] − x_discharge[0]（正 = 充冷）
    assert isinstance(net, float)
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest tests/test_mpc.py -k "cold_storage_net" -v`
Expected: FAIL — `KeyError: 'cold_storage'` 或断言失败

- [ ] **Step 3: 实现——_step_lp 提取段**

```python
# _step_lp dispatch 提取（extract_dispatch 后，source_ids 循环并列）：
    for s_id in model_input.storage_ids:
        if s_id != "cold_storage":
            continue
        dispatch_dict[s_id] = {}
        for z_id in model_input.zone_ids:
            ch = (model.x_charge[model.T.first(), s_id, z_id].value or 0.0)
            ds = (model.x_discharge[model.T.first(), s_id, z_id].value or 0.0)
            dispatch_dict[s_id][z_id] = ch - ds  # 正 = 充冷
```

- [ ] **Step 4: 跑测试确认通过**

Run: `uv run pytest tests/test_mpc.py -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add thermanexus/control/mpc.py tests/test_mpc.py
git commit -m "feat(control): _step_lp 蓄冷净充放 dispatch 输出（storage_commands 契约对齐）"
```

### Task 13: mpc_cooling_verify 第三断言

**Files:**
- Modify: `scripts/mpc_cooling_verify.py`
- Test: 脚本自身（运行验收）

- [ ] **Step 1: 修改脚本——蓄冷断言统计**

```python
# scripts/mpc_cooling_verify.py 完成分支（ok 统计段）追加：
    cs_charge_total = 0.0
    cs_discharge_total = 0.0
    for s in steps:
        # storage_commands 序列化：trajectory step 记录 storage_commands？
        # ——现状 steps 仅含 executed；蓄冷净充放已含在 executed["cold_storage"]{zone}
        net = sum(
            v for src, zones in s.get("executed", {}).items()
            if src == "cold_storage" for v in zones.values()
        )
        # net 正 = 充冷
        if net > 0:
            cs_charge_total += net
        else:
            cs_discharge_total += -net
    out["cold_storage_charge_mwh"] = round(cs_charge_total, 1)
    out["cold_storage_discharge_mwh"] = round(cs_discharge_total, 1)
    # 第三断言：蓄冷行为可见（充冷与放冷总量均 > 0）
    cs_ok = cs_charge_total > 0.0 and cs_discharge_total > 0.0
    out["cold_storage_active"] = cs_ok
    # ok 判定：comfort_viol == 0 and chiller_total > 0.0 and cs_ok
```

- [ ] **Step 2: 跑既有断言确认（数据未重生成时 blocked 语义不变）**

Run: `PYTHONPATH=. uv run python scripts/mpc_cooling_verify.py`
Expected: status=blocked 或 failed（sim 制冷物理未落地前）——脚本不崩

- [ ] **Step 3: 提交**

```bash
git add scripts/mpc_cooling_verify.py
git commit -m "feat(scripts): mpc_cooling_verify 蓄冷行为第三断言"
```

## Phase E — 数据重生成 + 版本 + 回归

### Task 14: composer/derived 重生成（SLURM）

**Files:** 数据产物（gitignored）——无代码改动
- [ ] **Step 1: 提交 composer 重跑作业（武汉——蓄冷字段 + meta zone 聚合）**

```bash
# scripts/sbatch_compose_xian.sbatch 为模板复制 wuhan 变体（或直接复用
# compose 命令）；蓄冷字段随 building_factory 代码生效：
sbatch scripts/sbatch_compose_wuhan.sbatch   # ~90min（OPTICS 瓶颈）
```
- [ ] **Step 2: 重生成 wuhan-001 derived（含 absorption_chiller 站点——spec §7 依赖 1）**

```bash
# forge 路径重生成 wuhan-001（场景含 cooling_demand + 溴化锂站点）：
uv run python scripts/regenerate_scenarios_s2.py --city wuhan-001 --skip-verify
# 校验 derived 物化（assemble.py _LP_UNIT_GUARD 防御断言在装配时自检）
```
- [ ] **Step 3: 验证派生数据**

```bash
uv run python -c "
import json
s = json.load(open('data/derived/wuhan-001/sources.json'))
assert any(x['technology']=='absorption_chiller' for x in s), 'chiller 缺失'
print('chiller sources:', sum(1 for x in s if x['technology']=='absorption_chiller'))
"
```

### Task 15: 168h 验收 + 版本 + 回归 + 提交

**Files:** `pyproject.toml`、`frontend/package.json`（+lock）、`CLAUDE.md`（决策记录）
- [ ] **Step 1: 跑 168h 闭环验收**

```bash
PYTHONPATH=. uv run python scripts/mpc_cooling_verify.py
# 期望：status=ok——comfort_viol=0、chiller_total>0、cold_storage_active=True
```
- [ ] **Step 2: 全量回归**

```bash
uv run pytest -v --cov=thermanexus --cov-report=term-missing 2>&1 | tail -5
uv run ruff check thermanexus/ thermasim/ contracts/ composer/ orchestration/
uv run mypy --strict thermanexus/ thermasim/ contracts/ composer/ orchestration/
```
Expected: 全绿（新增用例纳入 cov，无 80% 下限击穿）
- [ ] **Step 3: 版本 bump 0.1.46（四文件 + 检查 lock）**

```bash
# pyproject.toml version = "0.1.46"；uv lock 同步；frontend/package.json version
```
- [ ] **Step 4: 提交**

```bash
git add pyproject.toml uv.lock frontend/package.json frontend/package-lock.json
git commit -m "chore(release): 0.1.46 制冷物理 + 建筑级蓄冷（168h 闭环转绿）"
```

---

## 自审注记

- **spec 覆盖**：§3.1→T1；§3.2→T3；§3.3→T2/T4；§4.1→T5/T6；§4.2→T5/T7；§4.3→（四端声明，sim 侧 T9/T10，LP 侧无改动的验证在 T15）；§4.4→T8/T11/T12；§5.1→T9；§5.2→T10；§6→T13/T15；§7→T14/T15；§8 扩展点不实现。
- **兼容性**：所有新机制 None/空数组/空列表 → 跳过，旧场景逐字节等价（各 Task 回归断言覆盖）。
- **遗留已知项（spec §7 数据依赖）**：wuhan derived 需含 chiller 源；composer meta 需 zone 蓄冷聚合——T14 重生成解决。
- **风险**：168h 闭环 LP 每步 5s 超时预算（现状 0.5s 求解）——蓄冷变量增加模型规模，若超时需 K5→K3 或 horizon 缩短（spec 2026-08-10 先例），验收前在 T15 实测。
