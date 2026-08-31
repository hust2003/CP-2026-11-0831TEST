# 利旧匹配评分 + 换热站/二级网建模——实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 实现利旧匹配四维评分（空间/时间/温度/经济）+ 换热站 LP 约束（C18）+ 三路线对比第三轴 + 离线绿色基线工具。

**Architecture:** 合约层扩展（SubstationDef/ReuseScoringConfig/字段）→ 优化层经济性嵌入（扩展 CAPEX 进 cost 目标、C18 容量+热损双列表注册）→ 分析层纯函数评分（reuse.py）→ route_compare 升级两阶段（投资定容→运行调度）并加第三轴 → 离线 greenfield 对比脚本。利旧是经济最优的结果而非目标。

**Tech Stack:** Python 3.14, uv, Pyomo + HiGHS, NumPy, Pydantic, pytest, ruff, mypy --strict, TypeScript (frontend sync)。

设计 spec: `docs/superpowers/specs/2026-07-31-legacy-reuse-scoring-design.md`

---

## 任务总览与文件映射

| 任务 | 文件 | 职责 |
|------|------|------|
| 1 | `contracts/scenario.py`、`contracts/__init__.py`、`frontend/types/scenario.ts`、`tests/test_reuse_contracts.py` | SubstationDef/ReuseScoringConfig + 5 处字段扩展 + 前端同步 |
| 2 | `thermanexus/optimization/_base_model.py`、`tests/test_base_model.py` | `_substation_capacity`/`_substation_loss`/`_network_extension_cost` Param 注入 + `_crf` 迁移 |
| 3 | `thermanexus/optimization/constraints/_substation.py`、`__init__.py`、`_registry.py`、`tests/test_constraints/test_substation.py` | C18 容量约束 + 双列表注册 |
| 4 | `thermanexus/optimization/constraints/_thermal_balance.py`、`tests/test_constraints/test_substation.py` | C2 换热站热损门控 |
| 5 | `thermanexus/optimization/objectives.py`、`tests/test_objectives.py` | cost 目标扩展 CAPEX 项 |
| 6 | `thermanexus/analysis/reuse.py`、`tests/test_analysis/test_reuse.py` | 四维评分纯函数 |
| 7 | `thermanexus/optimization/investment.py`、`operation.py`、`thermanexus/analysis/route_compare.py`、`tests/test_analysis/test_route_compare.py` | 两阶段求解 + 第三轴 + 三维 Pareto |
| 8 | `scripts/experiments/reuse_greenfield.py`、`tests/test_scripts/test_reuse_greenfield.py` | 离线绿色基线工具 |
| 9 | 集成验证（无新代码文件） | e2e smoke + 全量回归 |

---

## Task 1: 合约层——SubstationDef + ReuseScoringConfig + 字段扩展

**Files:**
- Modify: `contracts/scenario.py`（SourceParams ~L128 后、NetworkConfig L629 后、LegacyNetworkConfig L876 后、ScenarioModel L936 后、LegacyNetworkConfig 与 ScenarioModel 之间）
- Modify: `contracts/__init__.py`
- Modify: `frontend/types/scenario.ts`
- Create: `tests/test_reuse_contracts.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_reuse_contracts.py
"""利旧评分 + 换热站合约模型测试。"""

from contracts import (
    LegacyNetworkConfig,
    NetworkConfig,
    ReuseScoringConfig,
    SourceParams,
    SubstationDef,
)


def test_substation_roundtrip_camel_case() -> None:
    sub = SubstationDef(
        id="st_01",
        zone_id="zone_a",
        capacity_MW=50.0,
        is_existing=True,
        replacement_value_CNY=3_000_000.0,
        heat_loss_pct=0.03,
        delta_T_ratio=1.4,
    )
    data = sub.model_dump(by_alias=True)
    assert data == {
        "id": "st_01",
        "zoneId": "zone_a",
        "capacityMw": 50.0,
        "isExisting": True,
        "replacementValueCny": 3_000_000.0,
        "heatLossPct": 0.03,
        "deltaTRatio": 1.4,
    }
    assert SubstationDef.model_validate(data) == sub


def test_reuse_scoring_defaults_all_none() -> None:
    cfg = ReuseScoringConfig()
    assert cfg.spatial_weight is None
    assert cfg.temporal_weight is None
    assert cfg.temperature_weight is None
    assert cfg.economic_weight is None


def test_source_params_new_fields_default_off() -> None:
    sp = SourceParams(name="geo_well")
    assert sp.distance_to_network_m == 0.0
    assert sp.intermittent is False


def test_network_config_replacement_fields() -> None:
    nc = NetworkConfig(pipes=[], pipe_replacement_cost_CNY_per_m=20_000.0)
    assert nc.pipe_lifetime_years == 30
    assert nc.pipe_replacement_cost_CNY_per_m == 20_000.0


def test_legacy_network_extension_cost_field_default_none() -> None:
    ln = LegacyNetworkConfig(
        pipes=[], max_heat_transfer_MW=100.0, supply_temp_C=110.0
    )
    assert ln.pipe_unit_cost_CNY_per_MW_m is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_reuse_contracts.py -v`
Expected: FAIL with `ImportError: cannot import name 'SubstationDef'`

- [ ] **Step 3: Implement contracts additions**

在 `contracts/scenario.py` 中：

(a) 在 LegacyNetworkConfig 与 ScenarioModel 之间（~L885 后）新增两个模型：

```python
class SubstationDef(BaseModel):
    """换热站资产定义——利旧评分与 C18 约束的数据源。

    Attributes
    ----------
    id : str
        换热站唯一标识。
    zone_id : str
        所属 zone 标识。
    capacity_MW : float
        换热站额定容量 [MW]。
    is_existing : bool
        是否为既有资产（保留则沉没，greenfield 按置换价值计费）。
    replacement_value_CNY : float
        置换价值 [CNY]——经济利旧率与绿色基线用。
    heat_loss_pct : float
        换热站热损比例 [0,1]，文献 2-5%，默认 3%。
    delta_T_ratio : float
        大温差升级系数——升级后同管输送能力倍率（太原案例 1.3-1.5），
        默认 1.0（未升级）。
    """

    id: str
    zone_id: str
    capacity_MW: float
    is_existing: bool = False
    replacement_value_CNY: float = 0.0
    heat_loss_pct: float = 0.03
    delta_T_ratio: float = 1.0

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class ReuseScoringConfig(BaseModel):
    """利旧评分权重配置。

    默认等权 0.25（归一化 Σw = 1）；显式设置某维度后，未设置维度
    权重为 0，设置值归一化到 Σw = 1。
    """

    spatial_weight: float | None = None
    temporal_weight: float | None = None
    temperature_weight: float | None = None
    economic_weight: float | None = None

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
```

(b) `SourceParams` 字段（`decay_schedule` 之后）追加：

```python
    distance_to_network_m: float = 0.0
    """接入既有管网的距离 [m]——0 = 本地无需扩展（利旧空间维度）。"""

    intermittent: bool = False
    """天气约束源标记——时间匹配度识别用；按可用性限出力（太阳能/风电/
    工业余热）时置 True；``source_type == "must_run"`` 不依赖此字段。"""
```

(c) `NetworkConfig` 字段（`pump_efficiency` 之后）追加：

```python
    pipe_replacement_cost_CNY_per_m: float | None = None
    """一次管网置换造价 [CNY/m]——绿色基线重建与经济利旧率用；None = 无数据。"""

    pipe_lifetime_years: int = 30
    """管道经济寿命 [yr]——扩展 CAPEX 年化用（管道与热源寿命不同）。"""
```

(d) `LegacyNetworkConfig` 字段（`is_looped` 之后）追加：

```python
    pipe_unit_cost_CNY_per_MW_m: float | None = None
    """管网扩展成本单价 [CNY/(MW·m)]——新源接入距离 × 单价进投资成本目标；
    None = 不激活扩展成本项。"""
```

(e) `ScenarioModel` 字段（`pricing` 之后）追加：

```python
    substations: list[SubstationDef] = Field(default_factory=list)
    reuse_scoring: ReuseScoringConfig = Field(default_factory=ReuseScoringConfig)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_reuse_contracts.py -v`
Expected: 5 passed

- [ ] **Step 5: Export from contracts/__init__.py**

在 `contracts/__init__.py` 的导出中加入（保持字母序/现有风格）：

```python
from contracts.scenario import (
    # ... 现有导入 ...
    ReuseScoringConfig,
    SubstationDef,
)
```
并加入 `__all__`。

- [ ] **Step 6: 前端类型同步（跨栈契约硬规则）**

在 `frontend/types/scenario.ts` 中（沿用文件内现有接口风格，camelCase、`| null` 表达 Pydantic None）：

```typescript
/** 换热站资产定义。Mirrors ``SubstationDef``. */
export interface SubstationDef {
    id: string;
    zoneId: string;
    capacityMw: number;
    isExisting: boolean;
    replacementValueCny: number;
    heatLossPct: number;
    deltaTRatio: number;
}

/** 利旧评分权重配置。Mirrors ``ReuseScoringConfig``. */
export interface ReuseScoringConfig {
    spatialWeight: number | null;
    temporalWeight: number | null;
    temperatureWeight: number | null;
    economicWeight: number | null;
}
```

并在现有 `SourceParams`（`distanceToNetworkM: number`、`intermittent: boolean`）、`NetworkConfig`（`pipeReplacementCostCnyPerM: number | null`、`pipeLifetimeYears: number`）、`LegacyNetworkConfig`（`pipeUnitCostCnyPerMWm: number | null`）、`ScenarioModel`（`substations: SubstationDef[]`、`reuseScoring: ReuseScoringConfig`）接口中追加对应字段。

- [ ] **Step 7: Verify frontend types**

Run: `cd frontend && npx tsc --noEmit`
Expected: zero errors

- [ ] **Step 8: Commit**

```bash
git add contracts/scenario.py contracts/__init__.py frontend/types/scenario.ts tests/test_reuse_contracts.py
git commit -m "feat(contracts): add SubstationDef, ReuseScoringConfig, legacy fields

SubstationDef (capacity/heat loss/delta_T ratio/replacement value) for
C18 and reuse scoring; ReuseScoringConfig weights; SourceParams
distance_to_network_m + intermittent; NetworkConfig pipe replacement
cost + lifetime; LegacyNetworkConfig pipe unit extension cost;
ScenarioModel substations + reuse_scoring. Frontend types synced.
"
```

---

## Task 2: 优化层——_base_model Param 注入 + _crf 迁移

**Files:**
- Modify: `thermanexus/optimization/_base_model.py`（`_legacy_capacity` 块 ~L304-311 之后；文件顶部或合适位置加 `_crf`）
- Modify: `tests/test_base_model.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_base_model.py 追加（文件末尾；沿用本文件 DummyConfig 与
# ModelInput 直构风格，ModelInput 必填字段参照本文件 L96 附近既有构造）

# ---------------------------------------------------------------------------
# 利旧匹配：换热站 + 扩展成本 Param 注入
# ---------------------------------------------------------------------------


class _DummySubstation:
    def __init__(self, sid, zone_id, capacity_MW, is_existing=False,
                 replacement_value_CNY=0.0, heat_loss_pct=0.03,
                 delta_T_ratio=1.0):
        self.id = sid
        self.zone_id = zone_id
        self.capacity_MW = capacity_MW
        self.is_existing = is_existing
        self.replacement_value_CNY = replacement_value_CNY
        self.heat_loss_pct = heat_loss_pct
        self.delta_T_ratio = delta_T_ratio


def _build_minimal(config, source_ids, n_t=2):
    """按本文件 L96 附近既有 ModelInput 构造模式建最小输入。"""
    from contracts import ModelInput
    from thermanexus.optimization._base_model import _build_base_model

    model_input = ModelInput(
        demand=np.ones((n_t, len(config.spatial.zones))) * 50.0,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=[z.id for z in config.spatial.zones],
        source_ids=source_ids,
        storage_ids=[],
        timesteps=list(range(n_t)),
    )
    return _build_base_model(config, model_input, ["capacity"])


def test_substation_params_injected_from_config():
    """config.substations 非空 → _substation_capacity/_substation_loss 注入。"""
    import pyomo.environ as pyo

    config = DummyConfig(zone_ids=["z1"], source_ids=["gas_boiler"], storage_ids=[])
    config.substations = [
        _DummySubstation("st_1", "z1", 50.0, delta_T_ratio=1.4),
        _DummySubstation("st_2", "z1", 30.0, heat_loss_pct=0.05),
    ]
    m = _build_minimal(config, ["gas_boiler"])
    assert hasattr(m, "_substation_capacity")
    assert hasattr(m, "_substation_loss")
    # 容量 = 50×1.4 + 30×1.0 = 100；热损 = (0.03×50 + 0.05×30)/80 = 0.0375
    assert pyo.value(m._substation_capacity["z1"]) == pytest.approx(100.0)
    assert pyo.value(m._substation_loss["z1"]) == pytest.approx(0.0375)


def test_extension_cost_param_annualised():
    """distance × unit_cost × CRF(pipe_lifetime_years) 注入为 Param[I]。"""
    import pyomo.environ as pyo

    config = DummyConfig(
        zone_ids=["z1"], source_ids=["geo", "gas_boiler"], storage_ids=[]
    )
    config.legacy_network = type(
        "Lg", (), {"pipe_unit_cost_CNY_per_MW_m": 2000.0}
    )()
    config.spatial.network.pipe_lifetime_years = 30
    config.economic.discount_rate = 0.05
    config.techno_economic = type(
        "Te",
        (),
        {
            "source_params": {
                "geo": type("Sp", (), {"distance_to_network_m": 40_000.0})(),
                "gas_boiler": type("Sp", (), {"distance_to_network_m": 0.0})(),
            }
        },
    )()
    m = _build_minimal(config, ["geo", "gas_boiler"])
    assert hasattr(m, "_network_extension_cost")
    # CRF(5%, 30) = 0.05×1.05^30/(1.05^30−1) ≈ 0.065051
    expected = 40_000.0 * 2000.0 * 0.065051
    assert pyo.value(m._network_extension_cost["geo"]) == pytest.approx(
        expected, rel=0.01
    )
    assert pyo.value(m._network_extension_cost["gas_boiler"]) == pytest.approx(0.0)


def test_extension_cost_param_inactive_without_legacy():
    """无 legacy_network / unit_cost None → Param 全零。"""
    import pyomo.environ as pyo

    config = DummyConfig(
        zone_ids=["z1"], source_ids=["gas_boiler"], storage_ids=[]
    )
    m = _build_minimal(config, ["gas_boiler"])
    assert pyo.value(m._network_extension_cost["gas_boiler"]) == pytest.approx(0.0)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_base_model.py -k "substation or extension_cost" -v`
Expected: FAIL（`AttributeError: ... has no attribute '_substation_capacity'`）

- [ ] **Step 3: Implement Param injection**

在 `thermanexus/optimization/_base_model.py` 中：

(a) 在文件顶部（`_is_grid_electric` 附近）添加 `_crf`（从 objectives.py 迁移，避免环导入）：

```python
def _crf(r: float, n: int) -> float:
    """Capital recovery factor: r(1+r)^n / ((1+r)^n - 1)."""
    if r == 0.0:
        return 1.0 / n
    return r * (1.0 + r) ** n / ((1.0 + r) ** n - 1.0)
```

(b) 在 `_legacy_capacity` 注入块（~L311）之后追加：

```python
    # -- 换热站（C18）----------------------------------------------------
    # zone 级聚合：容量 = Σ capacity_MW × delta_T_ratio；
    # 热损按容量加权平均 [0,1]。
    _substations = getattr(config, "substations", None) or []
    if _substations:
        _sub_cap: dict[str, float] = {}
        _sub_loss_num: dict[str, float] = {}
        _sub_loss_den: dict[str, float] = {}
        for _st in _substations:
            _sub_cap[_st.zone_id] = (
                _sub_cap.get(_st.zone_id, 0.0) + _st.capacity_MW * _st.delta_T_ratio
            )
            _sub_loss_num[_st.zone_id] = (
                _sub_loss_num.get(_st.zone_id, 0.0)
                + _st.heat_loss_pct * _st.capacity_MW
            )
            _sub_loss_den[_st.zone_id] = (
                _sub_loss_den.get(_st.zone_id, 0.0) + _st.capacity_MW
            )
        m._substation_capacity = pyo.Param(
            m.Z,
            initialize={z: _sub_cap.get(z, 0.0) for z in m.Z},
        )
        m._substation_loss = pyo.Param(
            m.Z,
            initialize={
                z: (
                    _sub_loss_num.get(z, 0.0) / _sub_loss_den[z]
                    if _sub_loss_den.get(z, 0.0) > 0.0
                    else 0.0
                )
                for z in m.Z
            },
        )

    # -- 网络扩展 CAPEX（利旧空间维度）-----------------------------------
    # 年化 [CNY/(MW·yr)] = distance_m × pipe_unit_cost_CNY_per_MW_m × CRF(lifetime)。
    # legacy_network 缺失或 unit_cost 为 None 时不激活（全零）。
    m._network_extension_cost = pyo.Param(
        m.I,
        initialize=0.0,
        mutable=False,
    )
    _lg_cfg = getattr(config, "legacy_network", None)
    _unit = getattr(_lg_cfg, "pipe_unit_cost_CNY_per_MW_m", None)
    _net_cfg = getattr(config.spatial, "network", None)
    _pipe_n = getattr(_net_cfg, "pipe_lifetime_years", 30)
    _te_cfg = getattr(config, "techno_economic", None)
    if _unit is not None and _te_cfg is not None:
        _ann = _unit * _crf(config.economic.discount_rate, _pipe_n)
        for _i in model_input.source_ids:
            _sp = _te_cfg.source_params.get(_i)
            if _sp is not None and _sp.distance_to_network_m > 0.0:
                m._network_extension_cost[_i] = _sp.distance_to_network_m * _ann
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_base_model.py -k "substation or extension_cost" -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add thermanexus/optimization/_base_model.py tests/test_base_model.py
git commit -m "feat(optimization): inject substation + network-extension params in base model

_substation_capacity / _substation_loss (zone-aggregated, delta_T_ratio
and capacity-weighted heat loss) and _network_extension_cost
(annualised CNY/(MW*yr) from distance x unit cost x CRF(pipe lifetime),
inactive without legacy config). Move _crf into _base_model so
objectives can import it without a cycle.
"
```

---

## Task 3: 优化层——C18 换热站容量约束 + 双列表注册

**Files:**
- Create: `thermanexus/optimization/constraints/_substation.py`
- Modify: `thermanexus/optimization/constraints/__init__.py`（import 行）
- Modify: `thermanexus/optimization/constraints/_registry.py`（INVESTMENT_CONSTRAINTS + OPERATION_CONSTRAINTS）
- Create: `tests/test_constraints/test_substation.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_constraints/test_substation.py
"""换热站容量约束（C18）测试。

覆盖场景：
  - 无 _substation_capacity → 工厂跳过
  - 无管网 P → 工厂跳过
  - 一次侧到达量受限于 zone 聚合容量（substation_capacity_limit）
  - C18b：C2 热平衡 zone 流入按 (1 − loss) 就地折减
"""

import pytest
import pyomo.environ as pyo


def _run_substation(model, cfg=None):
    import thermanexus.optimization.constraints._substation  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

    CONSTRAINT_REGISTRY["substation"](model, cfg, None)


def test_c18_skips_without_substation_capacity():
    m = pyo.ConcreteModel("c18_no_cap")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["gas_boiler"])
    m.S = pyo.Set(initialize=[])
    m.P = pyo.Set(initialize=[("z0", "z1")])
    m.x_transfer_delivered = pyo.Var(m.T, m.Z, m.Z, domain=pyo.NonNegativeReals)
    # _substation_capacity 刻意缺失

    _run_substation(m)
    assert not hasattr(m, "substation_capacity_limit")


def test_c18_skips_without_pipe_pairs():
    m = pyo.ConcreteModel("c18_no_pipe")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["gas_boiler"])
    m.S = pyo.Set(initialize=[])
    m.x_transfer_delivered = pyo.Var(m.T, m.Z, m.Z, domain=pyo.NonNegativeReals)
    m._substation_capacity = pyo.Param(m.Z, initialize={"z1": 60.0})

    _run_substation(m)
    assert not hasattr(m, "substation_capacity_limit")


def test_c18_limits_inflow_to_zone_capacity():
    m = pyo.ConcreteModel("c18_capacity")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1", "z2"])
    m.I = pyo.Set(initialize=["gas_boiler"])
    m.S = pyo.Set(initialize=[])
    m.P = pyo.Set(initialize=[("z1", "z2")])
    m.x_transfer_delivered = pyo.Var(m.T, m.Z, m.Z, domain=pyo.NonNegativeReals)
    m._substation_capacity = pyo.Param(m.Z, initialize={"z1": 0.0, "z2": 60.0})

    _run_substation(m)
    assert hasattr(m, "substation_capacity_limit")

    m.x_transfer_delivered[0, "z1", "z2"].set_value(50.0)
    assert pyo.value(m.substation_capacity_limit[0, "z2"].body) == pytest.approx(50.0)
    assert pyo.value(m.substation_capacity_limit[0, "z2"].upper) == pytest.approx(60.0)
    # z1 无入流对 → 0 ≤ 0
    assert pyo.value(m.substation_capacity_limit[0, "z1"].body) == pytest.approx(0.0)


def test_c18b_heat_loss_applied_to_zone_inflow():
    """C2 热平衡：zone 流入按 (1 − loss) 就地折减。"""
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

    m = pyo.ConcreteModel("c18b_loss")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1", "z2"])
    m.I = pyo.Set(initialize=["gas_boiler"])
    m.S = pyo.Set(initialize=[])
    m.P = pyo.Set(initialize=[("z1", "z2")])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_discharge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_charge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_transfer = pyo.Var(m.T, m.Z, m.Z, domain=pyo.NonNegativeReals)
    m.x_transfer_delivered = pyo.Var(m.T, m.Z, m.Z, domain=pyo.NonNegativeReals)
    m.demand = pyo.Param(m.T, m.Z, initialize={(0, "z1"): 100.0, (0, "z2"): 100.0})
    m._substation_loss = pyo.Param(m.Z, initialize={"z1": 0.0, "z2": 0.1})

    CONSTRAINT_REGISTRY["thermal_balance"](m, None, None)
    assert hasattr(m, "thermal_balance")

    # 显式初始化所有 x_out（未初始化 Var 参与表达式求值会报错）
    m.x_out[0, "gas_boiler", "z1"].set_value(0.0)
    m.x_out[0, "gas_boiler", "z2"].set_value(0.0)
    # z1 → z2 到达 100，z2 热损 10% → 有效流入 90；z2 无本地源
    m.x_transfer_delivered[0, "z1", "z2"].set_value(100.0)
    body = pyo.value(m.thermal_balance[0, "z2"].body)
    assert body == pytest.approx(-10.0)  # body − demand = 90 − 100

    # z1 有本地源 20 + 无入流 → body − demand = 20 − 100
    m.x_out[0, "gas_boiler", "z1"].set_value(20.0)
    body_z1 = pyo.value(m.thermal_balance[0, "z1"].body)
    assert body_z1 == pytest.approx(-80.0)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_constraints/test_substation.py -v`
Expected: FAIL（`KeyError: 'substation'`）

- [ ] **Step 3: Implement C18 factory**

```python
# thermanexus/optimization/constraints/_substation.py
"""换热站容量约束（C18）——一次侧到达量受限。

zone z 的一次侧到达（``x_transfer_delivered``，与 C2 热平衡流入项同一
变量，保证物理一致）受限于该 zone 换热站聚合容量::

    sum(x_transfer_delivered[t, src, z] for (src, z) in P) <= _substation_capacity[z]

``_substation_capacity`` 由 _base_model.py 从 ``config.substations`` 聚合
注入（Σ capacity_MW × delta_T_ratio）。大温差升级（delta_T_ratio > 1）
不改变 LP 结构——升级 vs 保留由场景变体对比决策。

注册到 INVESTMENT_CONSTRAINTS + OPERATION_CONSTRAINTS 双列表——换热站
是基础设施物理约束（同 C4 network、C8 tree），投资与运行 LP 都需要。
"""

import pyomo.environ as pyo

from thermanexus.optimization.constraints._registry import register


@register("substation")
def add_substation_constraints(model, config, model_input) -> None:
    if not hasattr(model, "_substation_capacity"):
        return
    if not hasattr(model, "P") or len(model.P) == 0:
        return

    def _capacity_rule(m, t, z):
        pairs = [(src, dst) for (src, dst) in m.P if dst == z]
        if not pairs:
            # 无入流 zone——Pyomo 6.x 拒绝平凡 True，必须返回 Feasible
            # （已实证：`0 <= cap` 折叠为 trivial Boolean 抛 InvalidConstraintError）
            return pyo.Constraint.Feasible
        inflow = sum(m.x_transfer_delivered[t, src, dst] for (src, dst) in pairs)
        return inflow <= m._substation_capacity[z]

    model.substation_capacity_limit = pyo.Constraint(
        model.T, model.Z, rule=_capacity_rule
    )
```

- [ ] **Step 4: Register the factory**

(a) `thermanexus/optimization/constraints/__init__.py` import 块（按字母序，`_siting` 前）加：

```python
import thermanexus.optimization.constraints._substation  # noqa: F401  C18
```

(b) `thermanexus/optimization/constraints/_registry.py`：
- `INVESTMENT_CONSTRAINTS` 末尾加 `"substation",`
- `OPERATION_CONSTRAINTS` 末尾加 `"substation",`

- [ ] **Step 5: Run test to verify it passes**

Run: `uv run pytest tests/test_constraints/test_substation.py -v`
Expected: 3 passed + 1 failed（`test_c18b_heat_loss_applied_to_zone_inflow` 属 Task 4 验收，本阶段预期仍红；失败值为 100.0 vs 90.0——断言按 Pyomo lhs 约定已就位）

- [ ] **Step 6: Commit**

```bash
git add thermanexus/optimization/constraints/_substation.py thermanexus/optimization/constraints/__init__.py thermanexus/optimization/constraints/_registry.py tests/test_constraints/test_substation.py
git commit -m "feat(optimization): add substation capacity constraint (C18)

Primary-side arrival per zone (x_transfer_delivered, same variable as
C2 inflow) capped by aggregated substation capacity x delta_T_ratio.
Registered in both INVESTMENT and OPERATION constraint lists (dual
registration like network/tree). Heat-loss gate in C2 lands in Task 4.
"
```

---

## Task 4: 优化层——C2 换热站热损门控

**Files:**
- Modify: `thermanexus/optimization/constraints/_thermal_balance.py`（C2 inflow 段 ~L30-39）
- Modify: `tests/test_constraints/test_substation.py`（已有 `test_c18b_heat_loss_applied_to_zone_inflow`——Task 3 Step 1 已写好，本任务实现使其通过）

- [ ] **Step 1: 确认失败测试已存在**

Run: `uv run pytest tests/test_constraints/test_substation.py::test_c18b_heat_loss_applied_to_zone_inflow -v`
Expected: FAIL（热损未被应用，body == 100.0 而非 90.0——Pyomo equality 约束 `.body` = lhs，demand 在 ub/lb 侧；断言与 `x_transfer` 初始化已在 Task 3 修正）

- [ ] **Step 2: Implement the gate**

在 `_thermal_balance.py` 的 inflow 构造处（`inflow = sum(...)` 之后）插入门控：

```python
        if hasattr(m, "P") and len(m.P) > 0:
            inflow = sum(
                m.x_transfer_delivered[t, src, dst]
                for (src, dst) in m.P if dst == z
            )
            # 换热站热损（C18b）：一次侧到达 → 二次侧可用，就地折减。
            # 不覆盖 x_transfer_delivered 原值——C4 管损约束依赖其定义。
            if hasattr(m, "_substation_loss"):
                inflow -= inflow * m._substation_loss[z]
```

- [ ] **Step 3: Run test to verify it passes**

Run: `uv run pytest tests/test_constraints/test_substation.py -v`
Expected: 4 passed

- [ ] **Step 4: Commit**

```bash
git add thermanexus/optimization/constraints/_thermal_balance.py tests/test_constraints/test_substation.py
git commit -m "feat(optimization): apply substation heat loss to C2 zone inflow (C18b)

When _substation_loss Param present, primary-side arrival is derated
in-place by (1 - loss) before entering the thermal balance. Pipe loss
(C4) and substation loss are distinct physical layers, modeled
separately; x_transfer_delivered values are not overwritten.
"
```

---

## Task 5: 优化层——cost 目标扩展 CAPEX 项

**Files:**
- Modify: `thermanexus/optimization/objectives.py`（删除本地 `_crf`，改从 `_base_model` 导入；cost rule CAPEX 段）
- Modify: `thermanexus/optimization/_base_model.py`（`_crf` 已迁移——Task 2 完成，无需再改）
- Modify: `tests/test_objectives.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_objectives.py 追加

def test_extension_capex_term_in_cost_objective() -> None:
    """cost 目标包含年化网络扩展成本项。"""
    import pyomo.environ as pyo

    from thermanexus.optimization.objectives import build_cost_objective

    m = pyo.ConcreteModel("ext_capex")
    m.T = pyo.Set(initialize=[0])
    m.I = pyo.Set(initialize=["geo"])
    m.Z = pyo.Set(initialize=["z1"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
    m._network_extension_cost = pyo.Param(m.I, initialize={"geo": 5000.0})
    m.x_new["geo", "z1"].set_value(10.0)

    build_cost_objective(m, None)
    # 5000 CNY/(MW·yr) × 10 MW = 50,000
    assert pyo.value(m.objective) == pytest.approx(50_000.0)


def test_extension_capex_zero_without_param() -> None:
    """无 _network_extension_cost → 无扩展成本项。"""
    import pyomo.environ as pyo

    from thermanexus.optimization.objectives import build_cost_objective

    m = pyo.ConcreteModel("no_ext")
    m.T = pyo.Set(initialize=[0])
    m.I = pyo.Set(initialize=["gas_boiler"])
    m.Z = pyo.Set(initialize=["z1"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new["gas_boiler", "z1"].set_value(10.0)

    build_cost_objective(m, None)
    assert pyo.value(m.objective) == pytest.approx(0.0)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_objectives.py -k "extension" -v`
Expected: FAIL（objective == 0.0 而非 50_000.0）

- [ ] **Step 3: Implement the objective term**

(a) `objectives.py` 顶部导入改为：

```python
from thermanexus.optimization._base_model import _crf, _is_grid_electric
```

删除本地 `_crf` 定义（Task 2 已迁移至 `_base_model.py`）。

(b) `build_cost_objective` 的 CAPEX 段（`if hasattr(m, "x_new"):` 块内、x_new 循环之后）追加：

```python
            # 网络扩展 CAPEX（利旧空间维度）——年化 [CNY/(MW·yr)]，
            # 由 _base_model.py 注入为 Param。仅 cost 目标含成本项
            # （emission 目标无成本项，见 spec H3 裁决）。
            if hasattr(m, "_network_extension_cost"):
                for i in m.I:
                    ext = pyo.value(m._network_extension_cost[i])
                    if ext == 0.0:
                        continue
                    for z in m.Z:
                        total += ext * m.x_new[i, z]
```

- [ ] **Step 4: Run full objectives test to verify no regression**

Run: `uv run pytest tests/test_objectives.py -v`
Expected: all pass（含 2 个新测试）

- [ ] **Step 5: Commit**

```bash
git add thermanexus/optimization/objectives.py tests/test_objectives.py
git commit -m "feat(optimization): network extension CAPEX term in cost objective

Annualised extension cost (CNY/(MW*yr), injected by _base_model) x
x_new added to the cost objective CAPEX block, gated on the Param and
x_new presence. Emission objective unchanged (H3). _crf now imported
from _base_model to avoid a circular import.
"
```

---

## Task 6: 分析层——reuse.py 四维评分

**Files:**
- Create: `thermanexus/analysis/reuse.py`
- Create: `tests/test_analysis/test_reuse.py`
- Modify: `docs/superpowers/specs/2026-07-31-legacy-reuse-scoring-design.md`（时间匹配度公式补储热项——spec 澄清，见 Step 1 说明）

- [ ] **Step 1: 澄清 spec 时间匹配度公式（含储热项）**

spec 四维表中时间匹配度当前为 `净负荷 = 需求 − Σ(不可调度源出力)`——该式无法体现储热缓冲效果（与设计意图"储热吸收间歇性"矛盾）。在 spec 中更新为：

```
时间匹配度 = 1 − σ(净负荷)/σ(不可调度供给)
净负荷[t] = Σ_z 需求[t,z] − Σ_z Σ_{i∈N} x_out[t,i,z] − Σ_z Σ_s (x_discharge − x_charge)[t,s,z]
N = source_type == "must_run" ∪ intermittent == True
σ 为跨 zone 求和后的时间维度标准差；分母 σ < 1e-9 → 1
```

并 commit：`git add docs/superpowers/specs/... && git commit -m "docs(spec): temporal score includes storage net term (buffering effect)"`

- [ ] **Step 2: Write the failing test**

```python
# tests/test_analysis/test_reuse.py
"""利旧匹配四维评分测试。"""

import numpy as np
import pytest

from thermanexus.analysis.reuse import (
    ReuseReport,
    compute_reuse_report,
    _spatial_score,
    _temporal_score,
    _temperature_score,
    _resolve_weights,
)


class _Sp:
    def __init__(self, source_type="new", intermittent=False, grade="medium",
                 capex_CNY_per_kW=2000.0, distance_to_network_m=0.0):
        self.source_type = source_type
        self.intermittent = intermittent
        self.grade = grade
        self.capex_CNY_per_kW = capex_CNY_per_kW
        self.distance_to_network_m = distance_to_network_m


class _Legacy:
    pipe_unit_cost_CNY_per_MW_m = 2000.0


class _Network:
    pipe_replacement_cost_CNY_per_m = 20_000.0
    pipe_lifetime_years = 30


class _Cfg:
    def __init__(self, source_params, legacy=None, network=None,
                 reuse_scoring=None, substations=None):
        self.techno_economic = type(
            "Te", (), {"source_params": source_params}
        )()
        self.legacy_network = legacy
        self.spatial = type(
            "Sp", (), {"network": network or _Network()}
        )()
        self.reuse_scoring = reuse_scoring
        self.substations = substations or []


def test_resolve_weights_defaults_equal() -> None:
    w = _resolve_weights(_Cfg({}))
    assert w == {"spatial": 0.25, "temporal": 0.25, "temperature": 0.25, "economic": 0.25}


def test_resolve_weights_partial_normalised() -> None:
    cfg = _Cfg({}, reuse_scoring=type("Rs", (), {"spatial_weight": 0.4})())
    w = _resolve_weights(cfg)
    assert w["spatial"] == pytest.approx(1.0)
    assert w["temporal"] == pytest.approx(0.0)


def test_spatial_score_no_data_neutral() -> None:
    assert _spatial_score(_Cfg({}), {"gas_boiler": {"z1": 10.0}}) == 1.0


def test_spatial_score_extension_penalises() -> None:
    cfg = _Cfg(
        {"geo": _Sp(distance_to_network_m=100.0, capex_CNY_per_kW=2000.0)},
        legacy=_Legacy(),
    )
    # ext = 1 MW × 100 m × 2000 = 200k；新源 CAPEX = 1 × 2000 × 1000 = 2M
    score = _spatial_score(cfg, {"geo": {"z1": 1.0}})
    assert score == pytest.approx(0.9)


def test_temporal_score_no_non_dispatchable_neutral() -> None:
    sp = {"gas_boiler": _Sp()}
    dispatch = {"gas_boiler": np.full((4, 1), 10.0)}
    demand = np.full((4, 1), 50.0)
    assert _temporal_score(dispatch, demand, sp) == 1.0


def test_temporal_score_unbuffered_mismatch_zero() -> None:
    # 不可调度源变幅 10；无储热 → 净负荷变幅与分母相同 → 0
    sp = {"chp": _Sp(source_type="must_run")}
    dispatch = {"chp": np.array([[30.0], [40.0], [30.0], [40.0]])}
    demand = np.full((4, 1), 50.0)
    score = _temporal_score(dispatch, demand, sp)
    assert score == pytest.approx(0.0)


def test_temporal_score_storage_buffers_to_one() -> None:
    # 储热净放电恰好抵消不可调度变幅 → 净负荷恒定 → 1.0
    sp = {"chp": _Sp(source_type="must_run")}
    dispatch = {"chp": np.array([[30.0], [40.0], [30.0], [40.0]])}
    demand = np.full((4, 1), 50.0)
    storage_net = np.array([[0.0], [-10.0], [0.0], [-10.0]])  # 放电为正
    score = _temporal_score(dispatch, demand, sp, storage_net=storage_net)
    assert score == pytest.approx(1.0)


def test_temperature_score_weighted_by_output() -> None:
    # supply 110°C；geo medium(75°C) 出力 10，gas_boiler high(120°C) 出力 90
    sp = {
        "geo": _Sp(grade="medium"),
        "gas_boiler": _Sp(grade="high"),
    }
    dispatch = {
        "geo": np.full((2, 1), 10.0),
        "gas_boiler": np.full((2, 1), 90.0),
    }
    score = _temperature_score(dispatch, sp, supply_temp_C=110.0)
    # (10×75/110 + 90×1) / 100 = (6.818 + 90)/100 = 0.96818
    assert score == pytest.approx((6.81818 + 90.0) / 100.0, rel=0.01)


def test_compute_reuse_report_composite() -> None:
    cfg = _Cfg(
        {
            "chp": _Sp(source_type="must_run", capex_CNY_per_kW=3000.0),
            "gas_boiler": _Sp(capex_CNY_per_kW=2000.0),
        },
        legacy=_Legacy(),
    )
    capacities = {"gas_boiler": {"z1": 10.0}}
    dispatch = {
        "chp": np.full((4, 1), 30.0),
        "gas_boiler": np.full((4, 1), 20.0),
    }
    demand = np.full((4, 1), 50.0)
    report = compute_reuse_report(cfg, capacities, dispatch, demand)
    assert isinstance(report, ReuseReport)
    assert set(report.scores) == {"spatial", "temporal", "temperature", "economic"}
    assert 0.0 <= report.composite <= 1.0
    assert "source" in report.asset_reuse
```

- [ ] **Step 3: Run test to verify it fails**

Run: `uv run pytest tests/test_analysis/test_reuse.py -v`
Expected: FAIL（`ModuleNotFoundError: No module named 'thermanexus.analysis.reuse'`）

- [ ] **Step 3b: 权重默认值落 data/config（用户要求 2026-07-31）**

权重是"用户可调旋钮，非代码常量"（scenario_defaults.yaml 头注释的既有约定）。四维默认权重（0.25 等权）在 data/config 指定，经场景构建器流入场景 JSON（自包含原则保留，场景 JSON 仍可覆盖）：

(a) `data/config/scenario_defaults.yaml` 末尾追加：

```yaml
# 利旧评分权重（reuse_scoring）——默认等权 0.25，归一化 Σw = 1。
# 场景 JSON 可覆盖；显式设置某维度后未设置维度权重为 0，设置值归一化。
reuse_scoring:
  spatial_weight: 0.25
  temporal_weight: 0.25
  temperature_weight: 0.25
  economic_weight: 0.25
```

(b) `thermanexus/forge/scenario_builder.py`：
- `ScenarioDefaults`（~L110 "Validated view"）加 `reuse_scoring` 子模型（四字段 `float = 0.25`，沿用该文件既有子模型风格，如 FuelPrices/ArchetypeMapping）
- `build()`（~L472）将 `defaults.reuse_scoring` 写入产出场景 JSON 的 `reuseScoring` 键（camelCase，与 scenario_to_config 消费一致；场景 JSON 若已有该键则不覆盖——场景显式值优先）

(c) 测试：`tests/test_scenario_builder.py` 加 2 个测试——默认场景 JSON 含 reuseScoring（0.25 × 4）；显式提供 reuse_scoring 时不被默认覆盖。

Run: `uv run pytest tests/test_scenario_builder.py tests/test_config.py -q`（预期全过）

(d) Commit：

```bash
git add data/config/scenario_defaults.yaml thermanexus/forge/scenario_builder.py tests/test_scenario_builder.py
git commit -m "feat(config): reuse scoring weights in scenario_defaults.yaml

Four-dimension weights default to equal 0.25 in data/config (user-facing
knobs per file convention), carried into scenario JSON by the builder
(camelCase reuseScoring, scenario value wins on conflict). reuse.py
still falls back to equal weights when absent (defensive).
"
```

- [ ] **Step 4: Implement reuse.py**

```python
"""利旧匹配评分——四维分项（空间/时间/温度/经济）+ 加权综合。

纯函数：输入为容量计划与调度的纯数值数组（调用层从求解后的模型提取），
零 Pyomo 依赖。消费方：route_compare.py 与 API 层。

四维定义（spec 2026-07-31，含储热项澄清）：
- spatial     1 − 扩展CAPEX / 新源总CAPEX
- temporal    1 − σ(净负荷) / σ(不可调度供给)
              净负荷[t] = Σ_z 需求 − Σ_z Σ_N 不可调度出力 − Σ_z Σ_S 储热净放电
- temperature Σ min(1, T_maxⁱ/supply_T)·x_outⁱ / Σ x_outⁱ
- economic    保留资产置换价值 / (保留 + 新建)置换价值

综合分 = Σ w_d × s_d，默认等权 0.25（归一化 Σw = 1）；显式设置后
未设置维度权重为 0，设置值归一化。

缺数据维度返回中性 1.0（无法度量 → 不惩罚）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

_GRADE_TEMP_DEFAULTS = {"high": 120.0, "medium": 75.0, "low": 55.0}
_DEFAULT_WEIGHTS = {
    "spatial": 0.25,
    "temporal": 0.25,
    "temperature": 0.25,
    "economic": 0.25,
}
_EPS = 1e-9


@dataclass
class ReuseReport:
    """四维利旧评分报告。"""

    scores: dict[str, float]
    """四维分项：spatial / temporal / temperature / economic。"""

    composite: float
    """加权综合分 [0,1]。"""

    asset_reuse: dict[str, float] = field(default_factory=dict)
    """资产类别利旧率：source / primary_pipe / substation（有数据时）。"""

    delta_T_upscale_MW: float = 0.0
    """大温差升级带来的输送能力提升量 [MW]。"""


def _resolve_weights(config) -> dict[str, float]:
    """四维权重：默认等权 0.25；显式设置后未设置维度为 0，设置值归一化。"""
    cfg = getattr(config, "reuse_scoring", None)
    weights = {
        "spatial": getattr(cfg, "spatial_weight", None),
        "temporal": getattr(cfg, "temporal_weight", None),
        "temperature": getattr(cfg, "temperature_weight", None),
        "economic": getattr(cfg, "economic_weight", None),
    }
    if all(w is None for w in weights.values()):
        return dict(_DEFAULT_WEIGHTS)
    total = sum(w for w in weights.values() if w is not None)
    if total == 0.0:
        return dict(_DEFAULT_WEIGHTS)
    return {k: (v if v is not None else 0.0) / total for k, v in weights.items()}


def _spatial_score(config, capacities: dict[str, dict[str, float]]) -> float:
    """空间匹配度 = 1 − 扩展CAPEX / 新源总CAPEX。缺数据 → 1.0。"""
    te = getattr(config, "techno_economic", None)
    lg = getattr(config, "legacy_network", None)
    if te is None or lg is None or lg.pipe_unit_cost_CNY_per_MW_m is None:
        return 1.0
    ext_capex = 0.0
    new_capex = 0.0
    for i, per_zone in capacities.items():
        sp = te.source_params.get(i)
        if sp is None:
            continue
        for z, cap in per_zone.items():
            ext_capex += cap * sp.distance_to_network_m * lg.pipe_unit_cost_CNY_per_MW_m
            new_capex += cap * sp.capex_CNY_per_kW * 1000.0
    if new_capex <= _EPS:
        return 1.0
    return float(np.clip(1.0 - ext_capex / new_capex, 0.0, 1.0))


def _temporal_score(
    dispatch: dict[str, np.ndarray],
    demand: np.ndarray,
    source_params: dict,
    storage_net: np.ndarray | None = None,
) -> float:
    """时间匹配度 = 1 − σ(净负荷)/σ(不可调度供给)。

    dispatch[i] 为 (T, Z) 数组；净负荷 = 需求 − 不可调度出力 − 储热净放电
    （放电为正）。跨 zone 求和后对时间求 σ。
    """
    non_dispatchable = [
        i
        for i, sp in source_params.items()
        if getattr(sp, "source_type", "new") == "must_run"
        or getattr(sp, "intermittent", False)
    ]
    nondisp = sum(
        dispatch[i] for i in non_dispatchable if i in dispatch
    )  # (T, Z)
    if len(nondisp) == 0:
        return 1.0
    nondisp_sum = nondisp.sum(axis=1)  # (T,)
    denom = float(np.std(nondisp_sum))
    if denom < _EPS:
        return 1.0
    net = demand.sum(axis=1) - nondisp_sum  # (T,)
    if storage_net is not None:
        net = net - storage_net.sum(axis=1)
    return float(np.clip(1.0 - float(np.std(net)) / denom, 0.0, 1.0))


def _temperature_score(
    dispatch: dict[str, np.ndarray],
    source_params: dict,
    supply_temp_C: float,
    grade_temp_map: dict[str, float] | None = None,
) -> float:
    """温度匹配度 = Σ min(1, T_maxⁱ/supply_T)·x_outⁱ / Σ x_outⁱ。

    ``grade_temp_map`` 为品位 → 最高供温映射（与 _base_model 的
    ``config.network_params.grade_temp_map`` 一致）；缺省用默认映射。
    """
    grade_map = grade_temp_map or _GRADE_TEMP_DEFAULTS
    num = 0.0
    den = 0.0
    for i, arr in dispatch.items():
        sp = source_params.get(i)
        if sp is None:
            continue
        t_max = grade_map.get(getattr(sp, "grade", "medium"), 90.0)
        ratio = min(1.0, t_max / supply_temp_C)
        total_out = float(arr.sum())
        num += ratio * total_out
        den += total_out
    if den <= _EPS:
        return 1.0
    return float(np.clip(num / den, 0.0, 1.0))


def _economic_score(config, capacities: dict[str, dict[str, float]]) -> float:
    """经济利旧率 = 保留资产置换价值 / (保留 + 新建)置换价值。"""
    te = getattr(config, "techno_economic", None)
    if te is None:
        return 1.0
    retained = 0.0
    new = 0.0
    for i, per_zone in capacities.items():
        sp = te.source_params.get(i)
        if sp is None:
            continue
        value = sum(cap for cap in per_zone.values()) * sp.capex_CNY_per_kW * 1000.0
        if getattr(sp, "source_type", "new") == "existing":
            retained += value
        else:
            new += value
    # 一次管网：既有管段保留价值
    net_cfg = getattr(config.spatial, "network", None)
    if net_cfg is not None and net_cfg.pipe_replacement_cost_CNY_per_m is not None:
        pipes = getattr(net_cfg, "pipes", []) or []
        for p in pipes:
            value = p.length_m * net_cfg.pipe_replacement_cost_CNY_per_m
            if getattr(p, "is_existing", False):
                retained += value
            else:
                new += value
    # 换热站：既有保留 / 新建按置换价值
    for st in getattr(config, "substations", None) or []:
        if getattr(st, "is_existing", False):
            retained += st.replacement_value_CNY
        else:
            new += st.replacement_value_CNY
    if retained + new <= _EPS:
        return 1.0
    return float(retained / (retained + new))


def _asset_reuse(config, capacities) -> dict[str, float]:
    """资产类别利旧率：source / primary_pipe / substation。"""
    te = getattr(config, "techno_economic", None)
    result: dict[str, float] = {}
    if te is not None:
        retained = 0.0
        total = 0.0
        for i, per_zone in capacities.items():
            sp = te.source_params.get(i)
            if sp is None:
                continue
            value = sum(cap for cap in per_zone.values()) * sp.capex_CNY_per_kW * 1000.0
            total += value
            if getattr(sp, "source_type", "new") == "existing":
                retained += value
        result["source"] = retained / total if total > _EPS else 1.0
    net_cfg = getattr(config.spatial, "network", None)
    if net_cfg is not None and net_cfg.pipe_replacement_cost_CNY_per_m is not None:
        pipes = getattr(net_cfg, "pipes", []) or []
        retained = sum(
            p.length_m * net_cfg.pipe_replacement_cost_CNY_per_m
            for p in pipes
            if getattr(p, "is_existing", False)
        )
        total = sum(
            p.length_m * net_cfg.pipe_replacement_cost_CNY_per_m for p in pipes
        )
        result["primary_pipe"] = retained / total if total > _EPS else 1.0
    substations = getattr(config, "substations", None) or []
    if substations:
        retained = sum(
            st.replacement_value_CNY for st in substations if st.is_existing
        )
        total = sum(st.replacement_value_CNY for st in substations)
        result["substation"] = retained / total if total > _EPS else 1.0
    # 二级管网：场景 JSON 尚无二级网管段数据源（M6 裁决）——数据出现后接入
    return result


def _delta_t_upscale_mw(config) -> float:
    """大温差升级输送能力提升量 = Σ capacity × (delta_T_ratio − 1)。"""
    return float(
        sum(
            st.capacity_MW * max(0.0, st.delta_T_ratio - 1.0)
            for st in getattr(config, "substations", None) or []
        )
    )


def compute_reuse_report(
    config,
    capacities: dict[str, dict[str, float]],
    dispatch: dict[str, np.ndarray],
    demand: np.ndarray,
    storage_net: np.ndarray | None = None,
) -> ReuseReport:
    """四维利旧评分——纯函数。

    Parameters
    ----------
    config : Config
        场景配置（techno_economic / legacy_network / spatial.network /
        substations / reuse_scoring）。
    capacities : dict[str, dict[str, float]]
        新源容量计划 {source_id: {zone_id: MW}}（投资 LP 的 x_new 值）。
    dispatch : dict[str, np.ndarray]
        各源出力 {source_id: ndarray (T, Z) [MW]}。
    demand : np.ndarray
        需求 (T, Z) [MW]。
    storage_net : np.ndarray | None
        储热净放电 (T, Z) [MW]（放电为正），无储热时为 None。

    Returns
    -------
    ReuseReport
        四维分项 + 综合分 + 资产类别利旧率 + 大温差提升量。
    """
    te = getattr(config, "techno_economic", None)
    source_params = getattr(te, "source_params", None) or {}
    supply_temp = getattr(getattr(config, "network_params", None), "supply_temp_C", 110.0)
    grade_map = getattr(
        getattr(config, "network_params", None), "grade_temp_map", None
    )
    scores = {
        "spatial": _spatial_score(config, capacities),
        "temporal": _temporal_score(dispatch, demand, source_params, storage_net),
        "temperature": _temperature_score(
            dispatch, source_params, supply_temp, grade_map
        ),
        "economic": _economic_score(config, capacities),
    }
    weights = _resolve_weights(config)
    composite = sum(weights[d] * scores[d] for d in scores)
    return ReuseReport(
        scores=scores,
        composite=float(composite),
        asset_reuse=_asset_reuse(config, capacities),
        delta_T_upscale_MW=_delta_t_upscale_mw(config),
    )
```

- [ ] **Step 5: Run test to verify it passes**

Run: `uv run pytest tests/test_analysis/test_reuse.py -v`
Expected: all pass（若 `test_temporal_score_unbuffered_mismatch_zero` 的精确 0.0 有浮点抖动，改用 `pytest.approx(0.0, abs=1e-6)`）

- [ ] **Step 6: ruff + mypy**

Run: `uv run ruff check thermanexus/analysis/reuse.py tests/test_analysis/test_reuse.py && uv run mypy --strict thermanexus/analysis/reuse.py`
Expected: no errors

- [ ] **Step 7: Commit**

```bash
git add thermanexus/analysis/reuse.py tests/test_analysis/test_reuse.py docs/superpowers/specs/2026-07-31-legacy-reuse-scoring-design.md
git commit -m "feat(analysis): four-dimension reuse scoring (reuse.py)

Spatial (extension CAPEX share), temporal (net-load variability with
storage buffering), temperature (derating-weighted output share),
economic (retained replacement value ratio) dimensions plus asset-class
breakdown and delta_T upscale. Pure functions, neutral 1.0 on missing
data. Spec clarified: temporal score includes storage net term.
"
```

---

## Task 7: 分析层——route_compare 两阶段升级 + 第三轴 + 三维 Pareto

**Files:**
- Modify: `thermanexus/optimization/investment.py`（提取 `add_investment_variables` helper）
- Modify: `thermanexus/optimization/operation.py`（提取 `fix_capacities` helper）
- Modify: `thermanexus/analysis/route_compare.py`（两阶段 `_solve_route`、`RouteResult` 扩展、三维 `_filter_pareto`）
- Modify: `tests/test_analysis/test_route_compare.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_analysis/test_route_compare.py 追加

class TestThreeDimPareto:
    def test_reuse_maximised_dominance(self) -> None:
        """利旧度最大化：reuse 更高者支配。"""
        from thermanexus.analysis.route_compare import (
            RouteResult,
            _filter_pareto,
        )

        # r1: 成本排放相同但利旧度更高 → 支配 r2
        r1 = RouteResult("a", "optimal", 1000.0, 100.0, 1.0, reuse_score=0.8)
        r2 = RouteResult("b", "optimal", 1000.0, 100.0, 1.0, reuse_score=0.5)
        pareto = _filter_pareto([r1, r2])
        assert [r.route_type for r in pareto] == ["a"]

    def test_reuse_tie_keeps_both(self) -> None:
        from thermanexus.analysis.route_compare import (
            RouteResult,
            _filter_pareto,
        )

        r1 = RouteResult("a", "optimal", 1000.0, 100.0, 1.0, reuse_score=0.5)
        r2 = RouteResult("b", "optimal", 1000.0, 100.0, 1.0, reuse_score=0.5)
        assert len(_filter_pareto([r1, r2])) == 2


class TestTwoStageRoutes:
    def test_route_results_include_reuse_fields(self) -> None:
        """两阶段求解后 RouteResult 含 reuse_score 与 reuse_breakdown。"""
        from thermanexus.analysis.route_compare import compare_routes

        zone_ids = ["z1"]
        source_ids = ["gas_boiler"]
        storage_ids = []
        n_t = 3

        config = _DummyConfig(zone_ids, source_ids, storage_ids, n_t)
        model_input = _make_model_input(zone_ids, source_ids, storage_ids, n_t)

        report = compare_routes(config, model_input)
        for route_result in report.routes:
            assert 0.0 <= route_result.reuse_score <= 1.0
            assert route_result.reuse_breakdown is not None
            assert set(route_result.reuse_breakdown) == {
                "spatial",
                "temporal",
                "temperature",
                "economic",
            }
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_analysis/test_route_compare.py -k "ThreeDim or TwoStage" -v`
Expected: FAIL（`RouteResult` 无 `reuse_score` 字段；`_filter_pareto` 未考虑 reuse）

- [ ] **Step 3: 提取 investment.py helper**

将 `build_investment_model` 中 x_new 添加 + capacity 补丁 + siting 上界逻辑（L29-63 区间）提取为模块级函数，`build_investment_model` 调用之：

```python
def add_investment_variables(model, config) -> None:
    """在基础模型上添加投资决策变量（投资 LP 与 route_compare 共用）。

    1. 添加 x_new[i,z] 决策变量；
    2. 删除 _build_base_model 中引用 x_capacity 的旧 capacity_limit，
       重建为 x_out ≤ x_new；
    3. 按 scenario override + siting 规则设置 x_new 上界。
    """
    model.x_new = pyo.Var(model.I, model.Z, domain=pyo.NonNegativeReals)

    model.del_component("capacity_limit")

    def _invest_capacity_rule(m, t, i, z):
        return m.x_out[t, i, z] <= m.x_new[i, z]

    model.capacity_limit = pyo.Constraint(
        model.T, model.I, model.Z, rule=_invest_capacity_rule
    )

    # ... 原 build_investment_model 中 siting 上界代码原样迁移 ...
```

`build_investment_model` 中对应代码块替换为 `add_investment_variables(model, config)` 一行调用。

- [ ] **Step 4: 提取 operation.py helper**

```python
def fix_capacities(model, capacities: dict[str, dict[str, float]]) -> None:
    """固定运行 LP 容量（operation.py 与 route_compare 共用）。

    删除默认 x_capacity (1e9) 与旧 capacity_limit，按 capacities 重建
    （旧约束闭包捕获旧 Param 对象，必须删除重建——见 operation.py 注释）。
    """
    model.del_component("capacity_limit")
    model.del_component("x_capacity")
    model.x_capacity = pyo.Param(
        model.I, model.Z,
        initialize={
            (i, z): capacities.get(i, {}).get(z, 0.0)
            for i in model.I
            for z in model.Z
        },
    )

    def _operation_capacity_rule(m, t, i, z):
        return m.x_out[t, i, z] <= m.x_capacity[i, z]

    model.capacity_limit = pyo.Constraint(
        model.T, model.I, model.Z, rule=_operation_capacity_rule
    )
```

`build_operation_model` 中对应代码块替换为 `fix_capacities(model, capacities)` 调用。

- [ ] **Step 5: 两阶段 _solve_route**

`route_compare.py` 修改：

(a) `RouteResult` 追加字段（dataclass 末尾，带默认值——保持既有位置参数构造兼容）：

```python
    reuse_score: float = 0.0
    """利旧综合分 [0,1]（cost 最优解容量计划 + 其调度计算）。"""

    reuse_breakdown: dict[str, float] | None = None
    """四维分项：spatial / temporal / temperature / economic。"""
```

(b) `_solve_route` 重写为两阶段：

```python
def _solve_route(
    config,
    model_input,
    constraint_names: list[str],
    solver_timeout_s: int = 600,
) -> RouteResult:
    """两阶段求解单条路线。

    阶段 1：投资 LP（典型日，cost 目标）定容量——x_new 由路线约束集
           决定，容量计划是路线差异的实质。
    阶段 2：运行 LP（固定容量，emission 目标）求调度 → 排放坐标。
    reuse 评分取 cost 最优解的容量计划 + 调度（spec H3 裁决）。

    串行求解（HiGHS CPU-bound）。
    """
    import numpy as np

    import pyomo.environ as pyo

    from thermanexus.analysis.reuse import compute_reuse_report
    from thermanexus.optimization.investment import add_investment_variables
    from thermanexus.optimization.operation import fix_capacities

    route_type = _route_type_for(constraint_names)

    # -- 阶段 1：投资 LP 定容 -------------------------------------------
    inv_model = _build_base_model(config, model_input, constraint_names)
    add_investment_variables(inv_model, config)
    cost_result = solve(inv_model, objective="cost", solver_timeout_s=solver_timeout_s)

    capacities: dict[str, dict[str, float]] = {
        i: {z: pyo.value(inv_model.x_new[i, z]) for z in inv_model.Z}
        for i in inv_model.I
    }

    # -- 阶段 2：运行 LP 调度（emission 坐标）---------------------------
    op_model = _build_base_model(config, model_input, constraint_names)
    fix_capacities(op_model, capacities)
    emission_result = solve(
        op_model, objective="emission", solver_timeout_s=solver_timeout_s
    )

    # -- reuse 评分（cost 解容量计划 + 运行调度）------------------------
    reuse_score = 0.0
    reuse_breakdown: dict[str, float] | None = None
    if cost_result.status == "optimal" and emission_result.status == "optimal":
        dispatch = {
            i: np.array(
                [
                    [pyo.value(op_model.x_out[t, i, z]) for z in op_model.Z]
                    for t in op_model.T
                ],
                dtype=float,
            )
            for i in op_model.I
        }
        storage_net = None
        if hasattr(op_model, "x_discharge") and hasattr(op_model, "x_charge"):
            storage_net = np.array(
                [
                    [
                        sum(
                            pyo.value(op_model.x_discharge[t, s, z])
                            - pyo.value(op_model.x_charge[t, s, z])
                            for s in op_model.S
                        )
                        for z in op_model.Z
                    ]
                    for t in op_model.T
                ],
                dtype=float,
            )
        demand = np.array(model_input.demand, dtype=float)
        report = compute_reuse_report(
            config, capacities, dispatch, demand, storage_net=storage_net
        )
        reuse_score = report.composite
        reuse_breakdown = report.scores

    # -- 状态综合（两次求解中较差者）-----------------------------------
    if cost_result.status == "optimal" and emission_result.status == "optimal":
        status = "optimal"
    elif cost_result.status == "infeasible" or emission_result.status == "infeasible":
        status = "infeasible"
    elif cost_result.status == "timeout" or emission_result.status == "timeout":
        status = "timeout"
    else:
        status = "error"

    total_cost = cost_result.objective if cost_result.objective is not None else float("inf")
    total_emission = (
        emission_result.objective if emission_result.objective is not None else float("inf")
    )
    total_time = cost_result.solver_time_s + emission_result.solver_time_s

    return RouteResult(
        route_type=route_type,
        status=status,
        total_cost_CNY=total_cost,
        total_emission_tCO2=total_emission,
        solve_time_s=total_time,
        reuse_score=reuse_score,
        reuse_breakdown=reuse_breakdown,
    )
```

(c) `_filter_pareto` 升级三维（reuse 最大化方向，spec M2 裁决）：

```python
def _filter_pareto(routes: list[RouteResult]) -> list[RouteResult]:
    """从路线结果中筛选非支配解（三维 Pareto）。

    路线 A 支配路线 B 当且仅当：
    ``cost_A <= cost_B`` 且 ``emission_A <= emission_B`` 且 ``reuse_A >= reuse_B``
    （利旧度最大化，与其他两轴方向相反），且至少有一个严格不等式。

    仅考虑 status == "optimal" 的结果。
    """
    valid = [r for r in routes if r.status == "optimal"]
    if len(valid) < 2:
        return valid

    pareto: list[RouteResult] = []
    for i, ri in enumerate(valid):
        dominated = False
        for j, rj in enumerate(valid):
            if i == j:
                continue
            if (
                rj.total_cost_CNY <= ri.total_cost_CNY
                and rj.total_emission_tCO2 <= ri.total_emission_tCO2
                and rj.reuse_score >= ri.reuse_score
                and (
                    rj.total_cost_CNY < ri.total_cost_CNY
                    or rj.total_emission_tCO2 < ri.total_emission_tCO2
                    or rj.reuse_score > ri.reuse_score
                )
            ):
                dominated = True
                break
        if not dominated:
            pareto.append(ri)

    pareto.sort(key=lambda r: r.total_cost_CNY)
    return pareto
```

- [ ] **Step 6: Run route_compare tests**

Run: `uv run pytest tests/test_analysis/test_route_compare.py -v`
Expected: all pass（含 2 个新测试 + 既有测试；既有 `test_all_three_routes_solve` 因两阶段求解变慢，超时仍 600s 内）

- [ ] **Step 7: 全量约束/优化回归**

Run: `uv run pytest tests/test_constraints/ tests/test_objectives.py tests/test_base_model.py -q`
Expected: all pass

- [ ] **Step 8: Commit**

```bash
git add thermanexus/optimization/investment.py thermanexus/optimization/operation.py thermanexus/analysis/route_compare.py tests/test_analysis/test_route_compare.py
git commit -m "feat(analysis): two-stage route comparison with reuse third axis

Each route now solves investment LP (typical days, cost) for capacity
decisions, then operation LP (fixed capacities, emission) for dispatch;
RouteResult carries reuse_score + four-dimension breakdown computed on
the cost-optimal plan (H2/H3). Pareto filter upgraded to 3D with reuse
maximized (M2). add_investment_variables / fix_capacities extracted as
shared helpers.
"
```

---

## Task 8: 脚本——离线绿色基线对比工具

**Files:**
- Create: `scripts/experiments/reuse_greenfield.py`
- Create: `tests/test_scripts/test_reuse_greenfield.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_scripts/test_reuse_greenfield.py
"""绿色基线场景变体改写规则测试。"""

import copy

from scripts.experiments.reuse_greenfield import build_greenfield_variant


class _Sp:
    def __init__(self, source_type="new", capex_CNY_per_kW=2000.0,
                 distance_to_network_m=0.0):
        self.source_type = source_type
        self.capex_CNY_per_kW = capex_CNY_per_kW
        self.distance_to_network_m = distance_to_network_m


class _Pipe:
    def __init__(self, length_m=1000.0, is_existing=True):
        self.length_m = length_m
        self.is_existing = is_existing


class _St:
    def __init__(self, replacement_value_CNY=3_000_000.0, is_existing=True):
        self.replacement_value_CNY = replacement_value_CNY
        self.is_existing = is_existing


def _cfg():
    class Te:
        source_params = {"coal_chp": _Sp("existing"), "hp": _Sp("new")}

    class Net:
        pipes = [_Pipe(), _Pipe(is_existing=False)]

    class Sp:
        network = Net()

    class Cfg:
        techno_economic = Te()
        spatial = Sp()
        legacy_network = type("Lg", (), {"pipe_unit_cost_CNY_per_MW_m": 2000.0})()
        substations = [_St(), _St(is_existing=False)]
        economic = type("Ec", (), {"discount_rate": 0.05})()

    return Cfg()


def test_greenfield_rewrites_existing_sources():
    """is_existing 源改写为 new；距离清零（无扩展项）。"""
    cfg = _cfg()
    variant = build_greenfield_variant(cfg)
    coal = variant.techno_economic.source_params["coal_chp"]
    assert coal.source_type == "new"
    assert coal.distance_to_network_m == 0.0
    # 原 config 不受影响（深拷贝）
    assert cfg.techno_economic.source_params["coal_chp"].source_type == "existing"


def test_greenfield_rewrites_pipes_and_substations():
    """全部管段/换热站标记为新建（不计入保留）。"""
    variant = build_greenfield_variant(_cfg())
    assert all(not p.is_existing for p in variant.spatial.network.pipes)
    assert all(not st.is_existing for st in variant.substations)


def test_greenfield_extension_cost_disabled():
    """绿色基线无扩展项：pipe_unit_cost 置 None。"""
    variant = build_greenfield_variant(_cfg())
    assert variant.legacy_network.pipe_unit_cost_CNY_per_MW_m is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_scripts/test_reuse_greenfield.py -v`
Expected: FAIL（`ModuleNotFoundError`）

- [ ] **Step 3: Implement the script**

```python
#!/usr/bin/env python3
"""绿色基线对比——利旧经济收益 = cost(greenfield) − cost(实际方案)。

离线报告工具（不进演示路径）：实验报告、论文、答辩材料——
"改造比全部新建省 X 亿元"。

改写规则（spec H4 裁决）：
- 热源：is_existing → new（CAPEX 用现有 capex_CNY_per_kW，无需新字段）
- 管网：全部管段标记为非既有（重建成本在 LP 外按
        pipe_replacement_cost_CNY_per_m × length 累计）
- 换热站：全部标记为非既有（LP 外按 replacement_value_CNY 累计）
- 扩展成本：pipe_unit_cost_CNY_per_MW_m 置 None（绿色基线无"扩展"概念，
  网络从零建，成本整体外计）

用法::

    uv run python scripts/experiments/reuse_greenfield.py <scenario.json>
"""

from __future__ import annotations

import copy
import json
import sys


def build_greenfield_variant(config):
    """深拷贝场景并改写为绿色基线变体（见模块 docstring 改写规则）。"""
    variant = copy.deepcopy(config)
    te = getattr(variant, "techno_economic", None)
    if te is not None:
        for sp in te.source_params.values():
            sp.source_type = "new"
            sp.distance_to_network_m = 0.0
    net_cfg = getattr(variant.spatial, "network", None)
    if net_cfg is not None:
        for p in getattr(net_cfg, "pipes", []) or []:
            p.is_existing = False
    for st in getattr(variant, "substations", None) or []:
        st.is_existing = False
    lg = getattr(variant, "legacy_network", None)
    if lg is not None:
        lg.pipe_unit_cost_CNY_per_MW_m = None
    return variant


def _off_lp_network_cost(config) -> float:
    """LP 外管网重建成本：Σ length_m × pipe_replacement_cost_CNY_per_m。"""
    net_cfg = getattr(config.spatial, "network", None)
    if net_cfg is None or net_cfg.pipe_replacement_cost_CNY_per_m is None:
        return 0.0
    return sum(
        p.length_m * net_cfg.pipe_replacement_cost_CNY_per_m
        for p in getattr(net_cfg, "pipes", []) or []
    )


def _off_lp_substation_cost(config) -> float:
    """LP 外换热站重建成本：Σ replacement_value_CNY。"""
    return sum(
        st.replacement_value_CNY for st in getattr(config, "substations", None) or []
    )


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if len(argv) < 1:
        print("usage: reuse_greenfield.py <scenario.json>", file=sys.stderr)
        return 2
    path = argv[0]

    from contracts import ScenarioModel
    from thermanexus.data.pipeline import run_scenario_pipeline

    scenario = ScenarioModel.model_validate(json.load(open(path, encoding="utf-8")))
    config = scenario  # pipeline 内部同样解析

    # 实际方案：完整管线 → 投资 LP cost 目标
    actual_result = run_scenario_pipeline(scenario.meta.id)
    actual_cost = actual_result.cost_objective  # 字段名以实现为准

    # 绿色基线变体
    variant = build_greenfield_variant(config)
    green_result = run_scenario_pipeline(variant.meta.id, scenario_override=variant)
    green_lp_cost = green_result.cost_objective
    green_cost = green_lp_cost + _off_lp_network_cost(variant) + _off_lp_substation_cost(variant)

    savings = green_cost - actual_cost
    print(json.dumps({
        "actual_cost_CNY": actual_cost,
        "greenfield_cost_CNY": green_cost,
        "reuse_savings_CNY": savings,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

注：`main()` 中 `run_scenario_pipeline` 的调用参数与返回字段名以实现为准——实现时先 `uv run python -c "from thermanexus.data.pipeline import run_scenario_pipeline; help(run_scenario_pipeline)"` 核对签名后接线。`build_greenfield_variant` 为纯函数，测试只覆盖它。

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_scripts/test_reuse_greenfield.py -v`
Expected: 3 passed

- [ ] **Step 5: ruff + mypy**

Run: `uv run ruff check scripts/experiments/reuse_greenfield.py tests/test_scripts/test_reuse_greenfield.py && uv run mypy --strict scripts/experiments/reuse_greenfield.py`
Expected: no errors

- [ ] **Step 6: Commit**

```bash
git add scripts/experiments/reuse_greenfield.py tests/test_scripts/test_reuse_greenfield.py
git commit -m "feat(scripts): offline greenfield baseline comparison tool

Deep-copy scenario variant (existing sources -> new, pipes/substations
marked non-existing, extension cost disabled) and report
reuse_savings = cost(greenfield) - cost(actual). Pure variant builder
is unit-tested; pipeline wiring verified at run time.
"
```

---

## Task 9: 集成验证

**Files:**
- Create: `tests/test_integration/test_reuse_e2e.py`（若 tests/test_integration 不存在则创建）
- 无其他代码修改

- [ ] **Step 1: Write the e2e smoke test（数据依赖跳过守卫）**

```python
# tests/test_integration/test_reuse_e2e.py
"""利旧评分端到端 smoke——存在真实场景数据时执行。

数据依赖（data/derived/*/scenario.json 由 composer 生成、非 git 跟踪）
缺失时跳过（对齐 5d86dda 的 skip 约定）。
"""

import json
import os
from pathlib import Path

import numpy as np
import pytest

_SCENARIO = Path("data/derived/default-001/scenario.json")

pytestmark = pytest.mark.skipif(
    not _SCENARIO.exists(), reason="scenario JSON not present (composer output)"
)


def test_reuse_e2e_with_substations():
    """真实场景 + 注入换热站/距离 → 投资+运行 LP 可解，reuse 报告可算。"""
    from contracts import ScenarioModel
    from thermanexus.analysis.reuse import compute_reuse_report
    from thermanexus.data.pipeline import assemble_model_input
    from thermanexus.optimization.investment import build_investment_model
    from thermanexus.optimization.operation import build_operation_model
    from thermanexus.optimization.solver import solve

    raw = json.loads(_SCENARIO.read_text(encoding="utf-8"))
    raw["substations"] = [
        {
            "id": "st_01", "zoneId": raw["spatial"]["zones"][0]["id"],
            "capacityMw": 80.0, "isExisting": True,
            "replacementValueCny": 4_000_000.0, "heatLossPct": 0.03,
            "deltaTRatio": 1.4,
        }
    ]
    scenario = ScenarioModel.model_validate(raw)

    # 数据管线（输入为典型日聚合 ModelInput）
    model_input = assemble_model_input(scenario)  # 签名以实现为准

    inv_model = build_investment_model(scenario, model_input)
    inv_result = solve(inv_model, objective="cost", solver_timeout_s=300)
    assert inv_result.status == "optimal"
    assert hasattr(inv_model, "substation_capacity_limit"), "C18 应激活"

    capacities = {
        i: {z: float(inv_model.x_new[i, z].value) for z in inv_model.Z}
        for i in inv_model.I
    }
    op_model = build_operation_model(scenario, model_input, capacities)
    op_result = solve(op_model, objective="emission", solver_timeout_s=300)
    assert op_result.status == "optimal"

    dispatch = {
        i: np.array(
            [[float(op_model.x_out[t, i, z].value) for z in op_model.Z]
             for t in op_model.T]
        )
        for i in op_model.I
    }
    demand = np.array(model_input.demand, dtype=float)
    report = compute_reuse_report(scenario, capacities, dispatch, demand)
    assert 0.0 <= report.composite <= 1.0
    assert report.delta_T_upscale_MW == pytest.approx(32.0)  # 80 × 0.4
```

- [ ] **Step 2: Run the e2e test（数据存在时）**

Run: `uv run pytest tests/test_integration/test_reuse_e2e.py -v`
Expected: PASS 或 SKIP（数据缺失时 skip，注明原因）

- [ ] **Step 3: 全量回归**

Run: `uv run pytest tests/ -q --cov=thermanexus --cov-report=term-missing`
Expected: ≥80% 覆盖率，全部通过（若个别既有测试因 route_compare 两阶段语义变化失败，按新语义修正断言）

- [ ] **Step 4: lint + types + frontend**

Run:
```bash
uv run ruff check thermanexus/ thermasim/ contracts/ composer/ scripts/experiments/
uv run mypy --strict thermanexus/ thermasim/ contracts/ composer/ scripts/experiments/
cd frontend && npx tsc --noEmit
```
Expected: no errors

- [ ] **Step 5: Commit**

```bash
git add tests/test_integration/
git commit -m "test: end-to-end reuse scoring integration verification"
```

---

## Verification Summary

| 任务 | 验证命令 | 预期 |
|------|----------|------|
| 1 | `pytest tests/test_reuse_contracts.py` + `npx tsc --noEmit` | 5 passed + 0 错误 |
| 2 | `pytest tests/test_base_model.py -k "substation or extension_cost"` | PASS |
| 3 | `pytest tests/test_constraints/test_substation.py` | 4 passed |
| 4 | `pytest tests/test_constraints/test_substation.py` | 4 passed |
| 5 | `pytest tests/test_objectives.py` | 全通过 |
| 6 | `pytest tests/test_analysis/test_reuse.py` + ruff + mypy | 全通过 |
| 7 | `pytest tests/test_analysis/test_route_compare.py` + 回归 | 全通过 |
| 8 | `pytest tests/test_scripts/test_reuse_greenfield.py` + ruff + mypy | 3 passed |
| 9 | `pytest tests/ -q --cov=thermanexus` | ≥80% + 全通过 |

## 关键注意事项

1. **两阶段 route_compare 的既有测试**：`_DummyConfig`（techno_economic=None）下 reuse 评分为中性 1.0，不影响断言；既有 RouteResult 位置参数构造因新字段带默认值不受影响。
2. **C18 双列表注册**：`substation` 必须在 INVESTMENT + OPERATION 两个列表中（spec H1），否则投资阶段容量决策缺换热站约束。
3. **reuse 评分输入约定**：统一取 cost 最优解（spec H3）——route_compare 阶段 1 定容、阶段 2 只取排放坐标。
4. **时序公式含储热项**：净负荷 = 需求 − 不可调度出力 − 储热净放电（spec 澄清，Task 6 Step 1）。
5. **`main()` 管线接线**：`run_scenario_pipeline` / `assemble_model_input` 签名以实际代码为准，实现时用 help() 核对（Task 8/9 注明）。
