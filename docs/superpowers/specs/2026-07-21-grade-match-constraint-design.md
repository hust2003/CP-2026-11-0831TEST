# 品位匹配约束——低温热源直供地板供暖

## 概要

在 LP 调度中增加品位匹配约束：低品位热源（T < 45°C, SourceParams.grade == "low"）的逐时出力不得超出该 zone 的地板辐射热需求，以防止 LP 用低温热满足高温负荷（散热器），强制"温度对口、梯级利用"。

## 背景

赛题 §3 明确要求"高品位燃烧型热源、中品位热泵型热源与低品位城市余热资源的梯级利用"。现有供温可行性约束（C6 `supply_temp`）仅门控热源能否达到当前管网供温，不限制低品位热源的出力规模——LP 可在低品位热源成本更低时用它满足全部热需求，包括本应由高温热源服务的散热器负荷。这违背了吴仲华"温度对口"原则，在㶲效率视角下造成品位浪费。

本约束补全了这一缺口，将赛题要求落地为可计算的 LP 约束形式。

## 数据流

```
data/config/scenario_defaults.yaml          contracts/archetypes.py
  └── building_floor_heating_fraction: {...}  └── BuildingArchetype.floor_heating_fraction
                     │                                     │
                     └────────── scenario_builder ──────────┘
                                         │
                                    Config (in-memory)
                                         │
                                    data/pipeline.py
                                         │
                                    ModelInput.demand_low_grade [T, Z]
                                         │
                                    _build_base_model()
                                         │
                                    m.demand_low_grade Param
                                         │
                                    _grade_match.py constraint
```

## 修改范围（4 层，6 文件）

### 1. 数据模型层

#### `contracts/scenario.py` — BuildingArchetype 新增字段

```
floor_heating_fraction: float = 0.5
```

字段说明：该建筑类型中采用地板辐射供暖的面积比例，无量纲 [0, 1]。余量 (1 − fraction) 为散热器或其他高温末端。

#### `data/config/scenario_defaults.yaml` — 新增映射

```yaml
building_floor_heating_fraction:
  residential_heavy: 0.7
  residential_light: 0.7
  commercial: 0.2
  industrial: 0.1
  southern_residential: 0.6
  southern_commercial: 0.2
```

`scenario_builder.py` 读取此映射，覆盖 `BuildingArchetype` 默认值。

#### `contracts/archetypes.py`

无需修改——ARCHETYPES 使用 BuildingArchetype 构造，新增字段由 Pydantic 默认值填充。scenario_defaults.yaml 的覆盖在 scenario_builder 层级完成。

### 2. 数据注入层

#### `contracts/model_input.py` — 新增可选字段

```python
demand_low_grade: np.ndarray | None = None  # [T, Z] 逐时低温热需求 [MW]
```

数据管线在计算 `demand[t,z]` 后，按该 zone 内各建筑原型的 `floor_heating_fraction` 加权聚合 `demand_low_grade[t,z]`。

单侧校验：`0 ≤ demand_low_grade[t,z] ≤ demand[t,z]`（pipeline.py 侧）。

#### `thermanexus/optimization/_base_model.py` — 条件创建 Param

在 `_build_base_model()` 中 `demand` Param 后添加：

```python
if model_input.demand_low_grade is not None:
    m.demand_low_grade = pyo.Param(
        m.T, m.Z,
        initialize={(t, z): float(model_input.demand_low_grade[ti, zi])
                    for ti, t in enumerate(model_input.timesteps)
                    for zi, z in enumerate(model_input.zone_ids)},
    )
    m.source_grade = pyo.Param(
        m.I,
        initialize={i: config.techno_economic.source_params[i].grade
                    for i in model_input.source_ids},
    )
```

`ModelInput.slice_time()` 传递 `demand_low_grade`。

### 3. 约束工厂层

新增文件：`thermanexus/optimization/constraints/_grade_match.py`

```python
"""品位匹配约束——低品位热源出力 ≤ 低温热需求。

低品位热源（SourceParams.grade == "low"）不得用以满足
应由散热器等高温末端承担的高品位热需求。
"""

import pyomo.environ as pyo
from thermanexus.optimization.constraints._registry import register


@register("grade_match")
def add_grade_match_constraint(model, config, model_input) -> None:
    if not hasattr(model, "demand_low_grade"):
        return
    low_grade_sources = [
        i for i in model.I
        if pyo.value(model.source_grade[i]) == "low"
    ]
    if not low_grade_sources:
        return

    def _rule(m, t, z):
        return (
            sum(m.x_out[t, i, z] for i in low_grade_sources)
            <= m.demand_low_grade[t, z]
        )

    model.grade_match = pyo.Constraint(model.T, model.Z, rule=_rule)
```

### 4. 注册与激活

`thermanexus/optimization/constraints/__init__.py` 新增：

```python
import thermanexus.optimization.constraints._grade_match  # noqa: F401  C15
```

`thermanexus/optimization/constraints/_registry.py` 将 `"grade_match"` 加入：

```python
INVESTMENT_CONSTRAINTS: list[str] = [
    ...,
    "high_grade",
    "grade_match",    # ← 新增
    "seasonal_storage",
]

OPERATION_CONSTRAINTS: list[str] = [
    ...,
    "high_grade",
    "grade_match",    # ← 新增
    "min_uptime",
]
```

## 向后兼容性

- `demand_low_grade` 缺失（None）→ 约束工厂 return，不创建约束 → 现有场景零影响
- 无低品位热源 → `low_grade_sources` 为空 → return，不创建约束
- BuildingArchetype 新增字段有默认值 → 所有现有构造代码不报错

## 测试计划

| 测试对象 | 测试内容 |
|---------|---------|
| `test_grade_match.py` | 人造 `demand_low_grade` 和低品位源 → 约束生效，x_out ≤ demand_low_grade |
| 同上 | `demand_low_grade=None` → 模型无 grade_match 约束 |
| 同上 | 无非低品位源 → 模型无 grade_match 约束 |
| 集成 | 含 grade_match 的全 LP solve → 低品位源出力未超限 |
| backward | 现有 test_constraints、test_pareto 等通过 |

## 未纳入范围

- 二次侧拓扑约束（热源直供 bypass 一次网的物理建模）——当前 LP 中低品位源仍接入一次网模型，仅限制其出力规模。物理 bypass 需要在 `physics/distribution.py` 中建模并扩展 LP 变量，属赛后深化方向。
- 连续温度级联（转运模型）——已列在 DECISIONS 的赛后方向中。
