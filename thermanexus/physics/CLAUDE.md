# CLAUDE.md — thermanexus/physics/

物理组件模型包——纯物理计算，零 Pyomo 依赖。本文件是 agent 开发 physics/ 模块时的唯一上下文入口。

## 依赖规则

```
physics/ 只依赖:
  - contracts/       (Pydantic models: SourceParams, StorageParams, BuildingArchetype, etc.)
  - NumPy            (数值计算)
  - 标准库

physics/ 禁止导入:
  - optimization/    (物理不依赖 LP —— R6)
  - data/            (物理不依赖数据管线)
  - control/         (物理不依赖控制)
  - Pyomo            (piecewise 重构后全部 build_constraints() 迁入 optimization/constraints/)
  - api/ 或 frontend/
```

## 外部依赖清单

physics/ 从 thermanexus 内部包 import 的确切符号：

| 导入符号 | 来源模块 | 用途 |
|---------|---------|------|
| `SourceParams` | `contracts` | 热源技术经济参数——构造 HeatSource 子类 |
| `StorageParams` | `contracts` | 储热技术经济参数——构造 ThermalStorage 子类 |
| `BuildingArchetype` | `contracts` | 1R1C 建筑热参数——构造 Building1R1C |
| `BuildingArchetypeRef` | `contracts` | 建筑集群引用——每 zone 的原型×栋数 |
| `NetworkParams` | `contracts` | 管网物理参数——供/回水温、地温、保温系数 |
| `SitingConstraints` | `contracts` | 空间选址约束（仅类型引用，不使用） |
| `PipeDef` | `contracts` | 管段定义——构造 PipeSegment |
| `NetworkConfig` | `contracts` | 管网配置——构造 DistrictHeatingNetwork |
| `numpy.ndarray` | `numpy` | 数值数组——PWL 断点、效率曲线 |

## 公开接口

physics/ 对外导出的符号（通过 `thermanexus.physics` 或子模块 import）：

| 导出符号 | 来源模块 | 消费方 |
|---------|---------|--------|
| `BuildingParams` | `thermanexus.physics.building` | data/（demand.py 构造 Building1R1C） |
| `Building1R1C` | `thermanexus.physics.building` | data/（demand.py 计算逐时需求）、control/（MPC 状态更新） |
| `ARCHETYPES` | `thermanexus.physics.building` | data/（demand.py 原型目录查询） |
| `RHO_AIR, CP_AIR, RHO_CP` | `thermanexus.physics.building` | 空气物性常数 |
| `PiecewiseLinear1D` | `thermanexus.physics.piecewise` | optimization/constraints/_piecewise.py（1D SOS2 断点数据） |
| `PiecewiseLinear2D` | `thermanexus.physics.piecewise` | optimization/constraints/_piecewise.py（2D SOS2 网格数据） |
| `ConvexHull` | `thermanexus.physics.piecewise` | optimization/constraints/_piecewise.py（CHP 可行域数据） |
| `SegmentedPipe` | `thermanexus.physics.piecewise` | optimization/constraints/_piecewise.py（管段分段热损数据） |
| `TwoNodeStorage` | `thermanexus.physics.piecewise` | optimization/constraints/_piecewise.py（储热双节点分层数据） |
| `HeatSource` (ABC) | `thermanexus.physics.heat_source` | optimization/（获取 efficiency/feasible_region/ramp 等物理属性） |
| `ThermalStorage` (ABC) | `thermanexus.physics.storage` | optimization/（获取 soc_recurrence_coeffs/soc_bounds 等） |
| `PipeSegment` | `thermanexus.physics.network` | 仅 tests（test_network.py / test_distribution.py / test_hydraulic_checker.py）+ physics 内部 distribution.py 复用（S1 T6 后 optimization 已不 import） |
| `DistrictHeatingNetwork` | `thermanexus.physics.network` | 仅 tests（test_network.py）——S1 T6 后 optimization 已不 import |
| `HydraulicFeasibilityReport` | `thermanexus.physics.network` | 仅 tests（test_network.py）——遗留类型，solver.py 反馈环已删 |
| `HydraulicInput` | `thermanexus.physics.network` | orchestration/api/routes/hydraulic.py（S1 T6 验证层一次后验输入） |
| `PipeViolation` | `thermanexus.physics.network` | orchestration/api/routes/hydraulic.py（违反项映射到 PipeFlowResult） |
| `HydraulicCheckReport` | `thermanexus.physics.network` | orchestration/api/routes/hydraulic.py（报告透传到 HydraulicResult） |
| `check_hydraulic_feasibility()` | `thermanexus.physics.network` | orchestration/api/routes/hydraulic.py（Hardy-Cross 一次后验，S1 T6） |
| `SecondaryNetwork` | `thermanexus.physics.distribution` | optimization/constraints/_tree.py（二次管网枝/环 LP） |
| `CarbonCaptureUnit` | `thermanexus.physics.capture_unit` | optimization/constraints/_capture.py（再生热/电耗/热回收） |
| `SOCRecurrenceCoeffs` | `thermanexus.physics.storage` | optimization/constraints/_storage.py（SOC 递推系数 α,β,γ） |
| `ThermalInertiaCoeffs` | `thermanexus.physics.network` | 仅 tests（test_network.py）——原 constraints/_network.py 热惰性约束已删，暂无优化层消费 |

## 模块职责与实现状态

| 模块 | 职责 | 状态 | 推导文档 |
|------|------|------|---------|
| `piecewise.py` | 5 种分段线性化纯数据类（零 Pyomo） | ✅ 完成（~160 行，28 tests） | algorithm/01 |
| `building.py` | 1R1C 建筑模型 + 建筑集群聚合 | ✅ 完成（383 行，36 tests） | A1, A2 |
| `heat_source.py` | 8 种热源 ABC + 子类——COP、可行域、min/max load、ramp | ✅ 完成（152 行，65 tests） | B1–B5 |
| `storage.py` | 5 种储热 ABC + 子类——SOC 动态、RTE、自放热系数 | ✅ 完成（61 行，30 tests） | D1, D2 |
| `network.py` | 一次管网：PipeSegment + DistrictHeatingNetwork + Hardy-Cross 水力校核（原 forge/hydraulic_checker.py） | ✅ 完成（~500 行，26 tests） | C1–C4 |
| `distribution.py` | 二次管网：SecondaryNetwork（枝/环拓扑，纯物理，约束迁入 _tree.py） | ✅ 完成（~120 行，11 tests） | C4 |
| `capture_unit.py` | 碳捕集单元——再生热、电耗、热回收（纯物理，约束迁入 _capture.py） | ✅ 完成（~60 行，7 tests） | G1 |

### piecewise.py — 已完成重构（2026-06-18）

纯数据类，零 Pyomo 依赖。5 个类：

```
PiecewiseLinear1D    # 1D SOS2: y = f(x), evaluate() 纯 NumPy
PiecewiseLinear2D    # 2D SOS2: z = f(x,y), bilinear interpolation
ConvexHull           # CHP 电-热可行域: A·[P_e, P_h] ≤ b
SegmentedPipe        # 管段分段热损: outlet_temp() 纯物理
TwoNodeStorage       # 储热双节点温度分层
```

`build_constraints()` 方法已迁入 `optimization/constraints/_piecewise.py`（5 个注册工厂）。
physics/piecewise.py 不再 import Pyomo。

### capture_unit.py — 已完成重构（2026-07-28）

纯物理计算，零 Pyomo 依赖。`add_to_model()` 方法已迁入
`optimization/constraints/_capture.py`（C9 注册工厂）。
physics/capture_unit.py 仅保留 `heat_demand_mw()` / `electricity_demand_mw()`
/ `recovered_heat_mw()` 三个纯系数方法。

### distribution.py — 已完成重构（2026-07-28）

纯物理计算，零 Pyomo 依赖。`add_to_model()` 方法已迁入
`optimization/constraints/_tree.py`（C8 注册工厂）。
physics/distribution.py 仅保留 `is_branched` / `parent_child_order()` /
`node_flow_balance()` 三个纯拓扑方法。

### building.py — 已完成

`BuildingParams` dataclass + `Building1R1C` + `ARCHETYPES` dict（6 原型）。
稳态热平衡：`Q_heat = [Σ UA·ΔT + ventilation − solar_gain − internal_gains]⁺`。
朝向分解（Sprint 3）将通过可选 `I_solar_ori` 参数扩展 `solar_gain()`。

## 实现顺序（包内依赖拓扑）

```
piecewise.py       ← 第 0 批：✅ 已完成。零 physics 内部依赖
building.py        ← ✅ 已完成
    ↓
heat_source.py     ← 第 1 批：依赖 config（SourceParams）+ piecewise（ConvexHull for CHP）
storage.py          ← 第 1 批：依赖 config（StorageParams）+ piecewise（TwoNodeStorage）
    ↓
network.py         ← ✅ 第 2 批：依赖 config（NetworkConfig, NetworkParams, PipeDef）
distribution.py    ← 第 2 批：依赖 building.py + network.py（复用 PipeSegment）
capture_unit.py    ← 第 2 批：依赖 config
```

## 实现规范

### 每个模块的统一结构

```python
"""模块 docstring：职责、推导文档引用、公共 API 列表。"""

from dataclasses import dataclass
from contracts import SourceParams  # 或其他所需类型
import numpy as np

class ModuleClass:
    """docstring：物理含义、公式引用（如 "见 A1 Eq. (3)"）。

    纯物理计算——零 Pyomo。physics/ 提供结构化系数 dataclass，
    optimization/constraints/ 将它们写入 Pyomo Param/Var/Constraint。
    """

    def __init__(self, params: SomeParams) -> None:
        """参数来源：config JSON → Pydantic → 传入此处。不做 I/O。"""
        ...

    def some_physical_property(self, x: float) -> float:
        """纯函数。不持有 Pyomo model 引用。"""
        ...
```

### 关键约定

1. **physics↔optimization 边界**：physics 提供结构化系数 dataclass（如 `SOCRecurrenceCoeffs(alpha, beta, gamma)`），optimization/constraints/ 读取并写入 Pyomo Param/Var/Constraint。physics 零 Pyomo import。
2. **数值参数来源**：推导文档 §3 参数表 → 代码默认值。若推导参数与 config JSON 不一致，以 config JSON 为准。
3. **方程引用格式**：docstring 中写 "见 A1 Eq. (3)"，不重复推导。
4. **温度单位**：全部 °C。热量单位：MW（非 kW，非 J）。与 `ModelInput` 数组和 Pyomo Var 单位一致。
5. **时间步长**：1h（无须参数化 dt，除非 MPC 层需要 sub-hour）。
6. **边界条件处理**：PWL 外插→夹紧到端点。COP 负温度→返回 min COP。
7. **可变参数**：需要 optimization 层可变的参数暴露为方法参数，不硬编码在 `__init__`。
8. **`__init__.py`**：只导出 public API。内部 helper 以 `_` 开头。

### heat_source.py 约定

- ABC + 8 子类 + 工厂方法 `HeatSource.from_params(params: SourceParams) -> HeatSource`
- `efficiency(T_ambient, T_supply)` 对热泵返回 COP，对燃烧源返回 η
- `feasible_region()` 仅 CoalCHP 返回 ConvexHull，其余返回 None
- `max_load(T_ambient)` 对热泵含 Bischi 2014 线性折减
- `emission_factor()` 仅燃烧源非零；biomass → 0（碳中性）

### storage.py 约定

- ABC + 5 子类 + 工厂方法 `ThermalStorage.from_params(params: StorageParams) -> ThermalStorage`
- `soc_recurrence_coeffs()` 返回 `SOCRecurrenceCoeffs(alpha, beta, gamma)` ——被 `constraints/_storage.py` 消费
- `min_charge_source_temp_C()` 仅 TCES 返回 150，其余返回 None——被 `constraints/_high_grade.py` 消费

### network.py 约定

- 图表示：邻接表，非邻接矩阵
- 管段流向：有向（正流 = from_node → to_node），LP 中作为有界连续变量
- `hydraulic_feasibility()` 为后验检查（解完 thermal LP 后调用），不进入 LP 约束
- 四个可选物理效应：热损、压损、传输延迟（Sprint 3）、热惰性（Sprint 4）

### distribution.py 约定

- `SecondaryNetwork` 统一类——`is_branched` 属性区分枝状（单入口）和环状（多入口）
- 复用 `network.PipeSegment`——不重复定义管段物理
- MST 热力站选址归属 `forge/siting_substation.py`（组合优化，非物理计算）

## Contract Test 规范

| 模块 | 测试文件 | 最低覆盖 | 关键断言 |
|------|---------|---------|---------|
| piecewise | `tests/test_piecewise.py` | 80% | ✅ 28 tests——PWL 端点值匹配、外插夹紧、2D 双线性一致性 |
| building | `tests/test_building.py` | 80% | ✅ 36 tests——1R1C 时间常数、稳态收敛、朝向分解一致性 |
| heat_source | `tests/test_heat_source.py` | 80% | COP 随 T_ambient 单调增、feasible_region 凸性 |
| storage | `tests/test_storage.py` | 80% | SOC 系数 ∈ [0,1]、RTE 匹配推导值 |
| network | `tests/test_network.py` | 80% | ✅ 20 tests——热损单调性、压损平方律、水力可行性 |
| distribution | `tests/test_distribution.py` | 80% | is_branched 正确判断、父→子流量守恒 |

Contract test 不依赖 Pyomo solve——测试物理计算，不测试优化。

## 上下文引用

- 全局约定 → [CLAUDE.md](../../CLAUDE.md)（Layer 0）
- 设计规格 → [docs/superpowers/specs/2026-06-19-physics-design.md](../../docs/superpowers/specs/2026-06-19-physics-design.md)
- 实现计划 → [docs/archived/plans/2026-06-19-physics-plan.md](../../docs/archived/plans/2026-06-19-physics-plan.md)
- 接口契约 → [docs/archived/interface-contracts.md](../../docs/archived/interface-contracts.md) §2
- 共享符号 → [docs/derivations/physics/_shared/](../../docs/derivations/physics/_shared/)
